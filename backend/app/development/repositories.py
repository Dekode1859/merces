"""Local storage adapters for the existing route and invoice-service interfaces."""

from base64 import b64decode, b64encode
from decimal import Decimal
from uuid import uuid4

from app.assets import normalize_image
from app.development.storage import now
from app.errors import ApiError
from app.invoices.calculations import money
from app.workspace.rules import tax_profile_data
from app.workspace.schemas import ClientInput


def record(account, data):
    stamp = now()
    return {
        "id": str(uuid4()),
        "account_id": str(account),
        "data": data,
        "created_at": stamp,
        "updated_at": stamp,
    }


def flattened(row):
    return {**row["data"], **{k: v for k, v in row.items() if k != "data"}}


class LocalProfiles:
    def __init__(self, store):
        self.store = store

    def get(self, account):
        with self.store.transaction() as tx:
            row = tx.get("issuer", account)
            tax = tx.get("tax", account)
            return (
                {**flattened(row), "tax_profile_id": tax["id"] if tax else None}
                if row
                else None
            )

    def replace(self, account, data):
        with self.store.transaction() as tx:
            tx.validate_branding(account, data["branding"])
            row = tx.get("issuer", account) or record(account, data)
            row.update(data=data, updated_at=now(), status="active")
            tx.put("issuer", account, row)
        return self.get(account)

    def patch(self, account, changes):
        with self.store.transaction() as tx:
            row = tx.get("issuer", account)
            if not row:
                return None
            if "branding" in changes:
                tx.validate_branding(account, changes["branding"])
            if changes:
                row.update(data={**row["data"], **changes}, updated_at=now())
                tx.put("issuer", account, row)
        return self.get(account)


class LocalWorkspace:
    def __init__(self, store):
        self.store = store

    def resolve_account(self, identity):
        return self.store.resolve_account(identity)

    def account(self, account, changes=None):
        with self.store.transaction() as tx:
            row = tx.require("account", account)
            if changes:
                row.update(changes, updated_at=now())
                tx.put("account", account, row)
            return row

    def settings(self, account, changes=None):
        with self.store.transaction() as tx:
            row = tx.require("settings", account)
            if changes:
                row.update(changes, updated_at=now())
                tx.put("settings", account, row)
            return row

    def tax_profile(self, account, changes=None, *, patch=False):
        with self.store.transaction() as tx:
            issuer = tx.get("issuer", account)
            if not issuer:
                raise ApiError(
                    404, "ISSUER_PROFILE_NOT_FOUND", "Set up a billing profile first."
                )
            row = tx.get("tax", account)
            if patch and not row or changes is None and not row:
                raise ApiError(
                    404, "TAX_PROFILE_NOT_FOUND", "Tax profile is not set up."
                )
            if changes is not None:
                data = tax_profile_data(row["data"] if row else {}, changes, patch)
                row = row or record(account, data)
                row.update(data=data, issuer_profile_id=issuer["id"], updated_at=now())
                tx.put("tax", account, row)
            result = flattened(row)
            result.pop("account_id", None)
            return result

    @staticmethod
    def client_record(tx, account, row):
        invoices = [
            i for i in tx.records("invoice", account) if i["client_id"] == row["id"]
        ]
        currencies = []
        for currency in sorted({i["currency"] for i in invoices}):
            selected = [i for i in invoices if i["currency"] == currency]
            currencies.append(
                {
                    "currency": currency,
                    "invoice_count": len(selected),
                    **{
                        name: money(
                            sum(
                                (
                                    Decimal(i["grand_total"])
                                    for i in selected
                                    if status is None or i["payment_status"] == status
                                ),
                                Decimal(0),
                            )
                        )
                        for name, status in (
                            ("billed_amount", None),
                            ("paid_amount", "paid"),
                            ("unpaid_amount", "unpaid"),
                        )
                    },
                }
            )
        return {
            **flattened(row),
            "metrics": {
                "invoice_count": len(invoices),
                "last_invoice_date": max(
                    (i["issue_date"] for i in invoices), default=None
                ),
                "currencies": currencies,
            },
        }

    def create_client(self, account, data):
        data = ClientInput.model_validate(data).model_dump(mode="json")
        with self.store.transaction() as tx:
            row = {
                **record(account, data),
                "status": "active",
                "archived_at": None,
            }
            tx.put("client", account, row)
            return self.client_record(tx, account, row)

    def client(self, account, client_id, changes=None):
        with self.store.transaction() as tx:
            row = tx.require("client", account, client_id)
            if changes:
                data = ClientInput.model_validate(
                    {**row["data"], **changes}
                ).model_dump(mode="json")
                row.update(data=data, updated_at=now())
                tx.put("client", account, row)
            return self.client_record(tx, account, row)

    def client_state(self, account, client_id, *, archive):
        with self.store.transaction() as tx:
            row = tx.require("client", account, client_id)
            row.update(
                status="archived" if archive else "active",
                archived_at=(row["archived_at"] or now()) if archive else None,
                updated_at=now(),
            )
            tx.put("client", account, row)
            return self.client_record(tx, account, row)

    def delete_client(self, account, client_id):
        with self.store.transaction() as tx:
            row = tx.require("client", account, client_id)
            if any(i["client_id"] == row["id"] for i in tx.records("invoice", account)):
                raise ApiError(
                    409,
                    "CLIENT_HAS_INVOICE_HISTORY",
                    "Archive clients with issued invoices.",
                )
            for draft in tx.records("draft", account):
                if draft["client_id"] == row["id"]:
                    draft["client_id"] = None
                    tx.put("draft", account, draft)
            tx.delete("client", account, client_id)

    def clients(self, account, *, status, search, sort, page, page_size):
        with self.store.transaction() as tx:
            rows = [
                r
                for r in tx.records("client", account)
                if (status == "all" or r["status"] == status)
                and (
                    not search
                    or search.lower() in r["data"]["display_name"].lower()
                    or search.lower() in (r["data"]["contact"]["email"] or "").lower()
                )
            ]
            field = sort.lstrip("-")
            rows.sort(
                key=lambda r: (
                    r["data"][field] if field == "display_name" else r[field],
                    r["id"],
                ),
                reverse=sort.startswith("-"),
            )
            offset = (page - 1) * page_size
            return {
                "items": [
                    self.client_record(tx, account, r)
                    for r in rows[offset : offset + page_size]
                ],
                "total": len(rows),
                "page": page,
                "page_size": page_size,
            }

    def client_summary(self, account):
        with self.store.transaction() as tx:
            rows = tx.records("client", account)
            return {
                "total_clients": len(rows),
                "active_clients": sum(r["status"] == "active" for r in rows),
                "archived_clients": sum(r["status"] == "archived" for r in rows),
                "served_clients": len(
                    {i["client_id"] for i in tx.records("invoice", account)}
                ),
            }


class LocalAssets:
    def __init__(self, store):
        self.store = store

    def upload(self, account, purpose, content_type, content):
        content, width, height = normalize_image(content_type, content)
        row = {
            "id": str(uuid4()),
            "purpose": purpose,
            "content_type": content_type,
            "content": b64encode(content).decode(),
            "size": len(content),
            "width": width,
            "height": height,
            "created_at": now(),
        }
        with self.store.transaction() as tx:
            tx.put("asset", account, row)
        return row

    def get(self, account, asset_id):
        with self.store.transaction() as tx:
            row = tx.require("asset", account, asset_id)
            return {**row, "content": b64decode(row["content"])}

    def delete(self, account, asset_id):
        with self.store.transaction() as tx:
            tx.require("asset", account, asset_id)
            issuer = tx.get("issuer", account)
            brandings = [issuer["data"]["branding"]] if issuer else []
            brandings.extend(
                i["issuer_snapshot"]["branding"] for i in tx.records("invoice", account)
            )
            if any(str(asset_id) in b.values() for b in brandings):
                raise ApiError(
                    409,
                    "ASSET_IN_USE",
                    "This asset is used by a billing profile or issued invoice.",
                )
            tx.delete("asset", account, asset_id)
