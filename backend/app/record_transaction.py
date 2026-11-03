"""Shared invoice rules over account-scoped records; storage owns atomic commits."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from app.errors import ApiError
from app.workspace.schemas import SettingsPatch


def now():
    return datetime.now(UTC).isoformat()


class RecordTransaction:
    def require(self, kind, account, identifier=None):
        value = self.get(kind, account, identifier)
        if value is None:
            raise ApiError(
                404, f"{kind.upper()}_NOT_FOUND", f"{kind.title()} was not found."
            )
        return value

    def settings(self, account):
        return {
            k: v
            for k, v in self.require("settings", account).items()
            if k in SettingsPatch.model_fields
        }

    def context(self, account, client_id, *, lock=False):
        issuer = self.get("issuer", account)
        tax = self.get("tax", account) if issuer else None
        client = self.require("client", account, client_id) if client_id else None
        return issuer, tax, client

    def draft(self, account, draft_id, *, lock=False):
        row = self.require("draft", account, draft_id)
        if row["status"] != "draft":
            raise ApiError(
                409, "DRAFT_FINALIZED", "This draft has already been finalized."
            )
        return row

    def save_draft(self, account, data, issuer_id, *, draft_id=None):
        stamp = now()
        old = self.draft(account, draft_id) if draft_id else None
        identifier = str(draft_id or uuid4())
        lines = data.pop("line_items")
        client = data.pop("client_id")
        row = {
            "id": identifier,
            "account_id": str(account),
            "issuer_profile_id": str(issuer_id) if issuer_id else None,
            "client_id": str(client) if client else None,
            "data": data,
            "status": "draft",
            "revision": old["revision"] + 1 if old else 1,
            "created_at": old["created_at"] if old else stamp,
            "updated_at": stamp,
            "line_items": [
                {
                    **{
                        k: v
                        for k, v in line.items()
                        if k not in ("id", "position", "line_total")
                    },
                    "id": str(line.get("id") or uuid4()),
                    "position": index,
                }
                for index, line in enumerate(lines, 1)
            ],
        }
        self.put("draft", account, row)
        return row

    def delete_draft(self, account, draft_id):
        self.draft(account, draft_id)
        self.delete("draft", account, draft_id)

    def draft_ids(self, account, page, page_size):
        rows = [r for r in self.records("draft", account) if r["status"] == "draft"]
        rows.sort(key=lambda r: (r["updated_at"], r["id"]), reverse=True)
        return [r["id"] for r in rows[(page - 1) * page_size : page * page_size]], len(
            rows
        )

    def replay(self, account, key, fingerprint):
        row = self.get("idempotency", account, f"{account}:{key}")
        if row and row["fingerprint"] != fingerprint:
            raise ApiError(
                409, "IDEMPOTENCY_KEY_REUSED", "Use a new key for a different command."
            )
        return row["response"] if row else None

    def remember(self, account, key, fingerprint, response):
        self.put(
            "idempotency",
            account,
            {
                "id": f"{account}:{key}",
                "fingerprint": fingerprint,
                "response": response,
            },
        )

    def issue(self, account, draft_id, invoice):
        draft = self.draft(account, draft_id)
        self.put("invoice", account, invoice)
        draft.update(status="finalized", updated_at=now())
        self.put("draft", account, draft)

    def invoice(self, account, invoice_id, *, lock=False):
        return self.require("invoice", account, invoice_id)

    def payment(self, account, invoice_id, paid_date):
        invoice = self.invoice(account, invoice_id)
        invoice.update(
            payment_status="paid" if paid_date else "unpaid",
            paid_date=paid_date.isoformat() if paid_date else None,
        )
        self.put("invoice", account, invoice)
        return {
            "invoice_id": invoice["id"],
            "payment_status": invoice["payment_status"],
            "paid_date": invoice["paid_date"],
        }

    def filtered_invoices(self, account, filters):
        rows = self.records("invoice", account)
        return [
            r
            for r in rows
            if (
                not filters.from_date
                or r["issue_date"] >= filters.from_date.isoformat()
            )
            and (not filters.to_date or r["issue_date"] <= filters.to_date.isoformat())
            and (
                not filters.payment_status
                or r["payment_status"] == filters.payment_status
            )
            and (not filters.client_id or r["client_id"] == str(filters.client_id))
            and (
                not filters.search
                or filters.search.lower() in r["client_snapshot"]["name"].lower()
                or filters.search in r["invoice_number_display"]
            )
        ]

    def invoice_ids(self, account, filters):
        rows = self.filtered_invoices(account, filters)
        field = filters.sort.lstrip("-")
        key = "grand_total" if field == "amount" else field
        rows.sort(
            key=lambda r: (Decimal(r[key]) if field == "amount" else r[key], r["id"]),
            reverse=filters.sort.startswith("-"),
        )
        offset = (filters.page - 1) * filters.page_size
        return [r["id"] for r in rows[offset : offset + filters.page_size]], len(rows)

    def report_rows(self, account, filters):
        return [
            {
                "grand_total": Decimal(r["grand_total"]),
                "payment_status": r["payment_status"],
                "client_id": r["client_id"],
                "services": len(r["line_items"]),
            }
            for r in self.filtered_invoices(account, filters)
        ]

    def require_client(self, account, client_id):
        self.require("client", account, client_id)

    def validate_branding(self, account, branding):
        for purpose in ("logo", "signature"):
            identifier = branding.get(f"{purpose}_asset_id")
            if identifier:
                asset = self.require("asset", account, identifier)
                if asset["purpose"] != purpose:
                    raise ApiError(
                        404, "ASSET_NOT_FOUND", "Branding asset purpose does not match."
                    )

    def asset_images(self, account, branding):
        from base64 import b64decode

        self.validate_branding(account, branding)
        return {
            purpose: {
                **self.require("asset", account, identifier),
                "content": b64decode(
                    self.require("asset", account, identifier)["content"]
                ),
            }
            for purpose in ("logo", "signature")
            if (identifier := branding.get(f"{purpose}_asset_id"))
        }
