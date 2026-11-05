"""Supabase Data API transport and transactions over the existing relational tables.

Only this server holds the secret key. All reads carry an account predicate; writes
are staged and committed by one restricted RPC using an account revision check.
"""

import json
import logging
from base64 import b64encode
from contextlib import contextmanager
from copy import deepcopy
from threading import Lock
from uuid import UUID

import httpx2

from app.cache import TTLCache
from app.errors import ApiError
from app.record_transaction import RecordTransaction
from app.supabase_config import configured_schema, schema_name
from app.workspace.schemas import SettingsPatch

logger = logging.getLogger(__name__)

TABLES = {
    "account": "accounts",
    "settings": "settings_profiles",
    "issuer": "issuer_profiles",
    "tax": "tax_profiles",
    "client": "clients",
    "draft": "draft_invoices",
    "invoice": "invoices",
    "asset": "assets",
    "idempotency": "idempotency_keys",
    "sequence": "invoice_sequences",
}


class SupabaseRest:
    def __init__(self, url, key, schema=None):
        self.url = url.rstrip("/") + "/rest/v1/"
        self.key = key
        self.schema = configured_schema() if schema is None else schema_name(schema)
        self.client = None
        self.lock = Lock()
        self.users = 0

    def open(self):
        with self.lock:
            self.users += 1

    def close(self):
        with self.lock:
            self.users = max(0, self.users - 1)
            if not self.users and self.client is not None:
                self.client.close()
                self.client = None

    def connection(self):
        with self.lock:
            if self.client is None:
                self.client = httpx2.Client(
                    timeout=20,
                    limits=httpx2.Limits(
                        max_connections=20,
                        max_keepalive_connections=10,
                        keepalive_expiry=30,
                    ),
                )
            return self.client

    def request(self, method, resource, *, params=None, body=None, count=False):
        headers = {
            "apikey": self.key,
            "Accept-Profile": self.schema,
            "Content-Profile": self.schema,
            "Content-Type": "application/json",
        }
        # Legacy service-role JWTs also work with local PostgREST test servers.
        # New sb_secret keys belong only in apikey, never in Bearer auth.
        if not self.key.startswith("sb_secret_"):
            headers["Authorization"] = f"Bearer {self.key}"
        if count:
            headers["Prefer"] = "count=exact"
        try:
            reply = self.connection().request(
                method,
                self.url + resource,
                params=params,
                content=json.dumps(body, default=str).encode()
                if body is not None
                else None,
                headers=headers,
            )
            reply.raise_for_status()
            data = reply.json()
            if not count:
                return data
            total = reply.headers.get("Content-Range", "*/*").rsplit("/", 1)[-1]
            return data, int(total) if total != "*" else None
        except httpx2.HTTPStatusError as error:
            # Never expose remote error details, SQL, request headers or credentials.
            try:
                problem = error.response.json()
            except (ValueError, OSError):
                problem = {}
            code = problem.get("message", "")
            known = {
                "ACCOUNT_DISABLED": (403, "This account is unavailable."),
                "CONCURRENT_ACCOUNT_CHANGE": (409, "Reload and retry the operation."),
                "IDEMPOTENCY_KEY_REUSED": (
                    409,
                    "Use a new key for a different command.",
                ),
                "CLIENT_HAS_INVOICE_HISTORY": (
                    409,
                    "Archive clients with issued invoices.",
                ),
                "ASSET_IN_USE": (409, "This asset is used by a profile or invoice."),
                "OWNED_RECORD_NOT_FOUND": (404, "Record was not found."),
            }
            if code in known:
                status, message = known[code]
                raise ApiError(status, code, message) from None
            logger.error("Supabase REST failed (HTTP %s).", error.response.status_code)
            raise ApiError(
                503, "DATABASE_UNAVAILABLE", "Supabase database operation failed."
            ) from None
        except (httpx2.TransportError, TimeoutError, OSError, ValueError):
            raise ApiError(
                503, "DATABASE_UNAVAILABLE", "Supabase database is unavailable."
            ) from None

    def rpc(self, name, **body):
        return self.request("POST", f"rpc/{name}", body=body)

    def rows(self, table, **filters):
        # Supabase's row cap must never silently truncate lists, metrics or reports.
        result = []
        offset = 0
        while True:
            page, total = self.request(
                "GET",
                table,
                count=True,
                params={
                    "select": "*",
                    "order": {
                        "idempotency_keys": "key",
                        "invoice_sequences": "financial_year",
                    }.get(table, "id"),
                    **filters,
                    "limit": 500,
                    "offset": offset,
                },
            )
            result.extend(page)
            if not page or (total is not None and len(result) >= total):
                return result
            offset += len(page)


class RestStore:
    def __init__(self, url, key, schema=None):
        self.api = SupabaseRest(url, key, schema)
        self.identities = TTLCache(capacity=1024)

    def resolve_account(self, identity):
        cached = self.identities.get(identity)
        if cached is not None:
            return cached
        account = UUID(
            self.api.rpc(
                "merces_resolve_account",
                p_issuer=identity.issuer,
                p_subject=identity.subject,
                p_email=identity.email,
            )
        )
        self.identities.put(identity, account)
        return account

    def revision(self, account):
        rows = self.api.rows("accounts", id=f"eq.{account}", select="id,data_revision")
        if not rows:
            raise ApiError(404, "ACCOUNT_NOT_FOUND", "Account was not found.")
        return rows[0]["data_revision"]

    @contextmanager
    def transaction(self):
        transaction = RestTransaction(self.api)
        try:
            yield transaction
        except ApiError as error:
            # A concurrent commit can change a resource between REST reads. Let
            # finalization rebuild its command instead of reporting a false 404
            # or DRAFT_FINALIZED after an idempotency lookup saw the old state.
            if error.status in (404, 409, 422) and transaction.account is not None:
                transaction.check_revision()
            raise
        else:
            transaction.commit()


class RestTransaction(RecordTransaction):
    def __init__(self, api):
        self.api = api
        self.account = None
        self.revision = None
        self.operations = []
        self.staged = {}
        self.response = None
        self.reads = {}
        self.collections = {}

    def scope(self, account):
        account = str(UUID(str(account)))
        if self.account is not None:
            if account != self.account:
                raise ValueError("A transaction can access only one account.")
            return
        rows = self.api.rows("accounts", id=f"eq.{account}")
        if not rows:
            raise ApiError(404, "ACCOUNT_NOT_FOUND", "Account was not found.")
        self.account = account
        self.revision = rows[0]["data_revision"]

    def filters(self, kind, account, identifier=None):
        self.scope(account)
        if kind == "account":
            return {"id": f"eq.{self.account}"}
        if kind in ("tax", "sequence"):
            issuer = self.get("issuer", account)
            return (
                {
                    "account_id": f"eq.{self.account}",
                    "issuer_profile_id": f"eq.{issuer['id']}",
                }
                if issuer
                else None
            )
        result = {"account_id": f"eq.{self.account}"}
        if identifier is not None:
            field = "key" if kind == "idempotency" else "id"
            value = str(identifier)
            if kind == "idempotency":
                value = value.removeprefix(f"{self.account}:")
            result[field] = f"eq.{value}"
        return result

    def decode(self, kind, row):
        if kind == "account":
            settings = self.get("settings", self.account)
            return {
                **{
                    key: row[key]
                    for key in (
                        "id",
                        "email",
                        "display_name",
                        "status",
                        "created_at",
                        "updated_at",
                    )
                },
                "settings_profile_id": settings["id"],
            }
        if kind == "settings":
            return {
                **SettingsPatch().model_dump(mode="json"),
                **row["data"],
                **{k: v for k, v in row.items() if k != "data"},
            }
        if kind == "asset":
            content = bytes.fromhex(row["content"][2:])
            return {**row, "content": b64encode(content).decode(), "size": len(content)}
        if kind == "invoice":
            lines = self.api.rows(
                "invoice_line_items",
                invoice_id=f"eq.{row['id']}",
                account_id=f"eq.{self.account}",
            )
            lines.sort(key=lambda line: line["position"])
            return {
                **row["data"],
                "line_items": [line["data"] for line in lines],
                "payment_status": row["payment_status"],
                "paid_date": row["paid_date"],
            }
        if kind == "draft":
            lines = self.api.rows(
                "draft_invoice_line_items",
                draft_invoice_id=f"eq.{row['id']}",
                account_id=f"eq.{self.account}",
            )
            lines.sort(key=lambda line: line["position"])
            return {
                **row,
                "line_items": [
                    {**line["data"], "id": line["id"], "position": line["position"]}
                    for line in lines
                ],
            }
        if kind == "tax":
            return {**row, "account_id": self.account}
        if kind == "idempotency":
            return {**row, "id": f"{self.account}:{row['key']}"}
        return row

    def get(self, kind, account, identifier=None):
        filters = self.filters(kind, account, identifier)
        if filters is None:
            return None
        if identifier is not None and (kind, str(identifier)) in self.staged:
            return deepcopy(self.staged[kind, str(identifier)])
        if identifier is None:
            for (staged_kind, _), value in self.staged.items():
                if staged_kind == kind:
                    return deepcopy(value)
        cache_key = (kind, str(identifier))
        if cache_key not in self.reads:
            rows = self.api.rows(TABLES[kind], **filters)
            self.reads[cache_key] = self.decode(kind, rows[0]) if rows else None
        return deepcopy(self.reads[cache_key])

    def records(self, kind, account):
        filters = self.filters(kind, account)
        if kind not in self.collections:
            rows = self.api.rows(TABLES[kind], **filters) if filters is not None else []
            self.collections[kind] = {row["id"]: self.decode(kind, row) for row in rows}
        values = deepcopy(self.collections[kind])
        for (staged_kind, identifier), value in self.staged.items():
            if staged_kind == kind:
                if value is None:
                    values.pop(identifier, None)
                else:
                    values[identifier] = deepcopy(value)
        return list(values.values())

    def put(self, kind, account, value):
        self.scope(account)
        value = deepcopy(value)
        self.staged[kind, str(value["id"])] = value
        self.operations.append({"action": "put", "kind": kind, "value": value})

    def delete(self, kind, account, identifier):
        self.scope(account)
        self.staged[kind, str(identifier)] = None
        self.operations.append(
            {"action": "delete", "kind": kind, "id": str(identifier)}
        )

    def next_number(self, issuer_id, financial_year):
        issuer = self.require("issuer", self.account)
        if str(issuer_id) != issuer["id"]:
            raise ValueError("Sequence does not belong to this account.")
        rows = self.api.rows(
            "invoice_sequences",
            issuer_profile_id=f"eq.{issuer_id}",
            account_id=f"eq.{self.account}",
            financial_year=f"eq.{financial_year}",
            order="financial_year",
        )
        number = rows[0]["last_number"] + 1 if rows else 1
        self.put(
            "sequence",
            self.account,
            {
                "id": f"{issuer_id}:{financial_year}",
                "issuer_profile_id": str(issuer_id),
                "financial_year": financial_year,
                "number": number,
            },
        )
        return number

    def remember(self, account, key, fingerprint, response):
        super().remember(account, key, fingerprint, response)
        self.response = response

    def commit(self):
        if self.account is None:
            return
        result = self.api.rpc(
            "merces_commit_records",
            p_account=self.account,
            p_revision=self.revision,
            p_operations=self.operations,
        )
        # A concurrent identical idempotent command may have committed first.
        if result is not None and self.response is not None:
            self.response.clear()
            self.response.update(result)

    def check_revision(self):
        self.api.rpc(
            "merces_commit_records",
            p_account=self.account,
            p_revision=self.revision,
            p_operations=[],
        )
