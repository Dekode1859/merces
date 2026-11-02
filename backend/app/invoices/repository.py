from contextlib import contextmanager
from uuid import uuid4

from psycopg import sql
from psycopg.types.json import Jsonb

from app.assets import AssetRepository
from app.errors import ApiError


class InvoiceRepository:
    def __init__(self, database):
        self.database = database

    @contextmanager
    def transaction(self):
        with self.database.connect() as connection:
            yield InvoiceTransaction(connection)


class InvoiceTransaction:
    """PostgreSQL adapter. Business rules live in InvoiceService."""

    def __init__(self, connection):
        self.connection = connection

    def validate_branding(self, account, branding):
        AssetRepository.validate_branding(self.connection, account, branding)

    def asset_images(self, account, branding):
        self.validate_branding(account, branding)
        images = {}
        for purpose in ("logo", "signature"):
            asset_id = branding.get(f"{purpose}_asset_id")
            if asset_id:
                images[purpose] = self.connection.execute(
                    "SELECT content, width, height FROM invoicing.assets WHERE "
                    "account_id = %s AND id = %s",
                    (account, asset_id),
                ).fetchone()
        return images

    def settings(self, account):
        return self.connection.execute(
            "SELECT data FROM invoicing.settings_profiles WHERE account_id = %s",
            (account,),
        ).fetchone()["data"]

    def context(self, account, client_id, *, lock=False):
        issuer = self.connection.execute(
            "SELECT * FROM invoicing.issuer_profiles WHERE account_id = %s"
            + (" FOR SHARE" if lock else ""),
            (account,),
        ).fetchone()
        tax = (
            self.connection.execute(
                "SELECT * FROM invoicing.tax_profiles WHERE issuer_profile_id = %s"
                + (" FOR SHARE" if lock else ""),
                (issuer["id"],),
            ).fetchone()
            if issuer
            else None
        )
        client = (
            self.connection.execute(
                "SELECT * FROM invoicing.clients WHERE account_id = %s AND id = %s"
                + (" FOR SHARE" if lock else ""),
                (account, client_id),
            ).fetchone()
            if client_id
            else None
        )
        if client_id and client is None:
            raise ApiError(404, "CLIENT_NOT_FOUND", "Client was not found.")
        return issuer, tax, client

    def draft(self, account, draft_id, *, lock=False):
        row = self.connection.execute(
            "SELECT * FROM invoicing.draft_invoices WHERE account_id = %s AND id = %s"
            + (" FOR UPDATE" if lock else " FOR SHARE"),
            (account, draft_id),
        ).fetchone()
        if row is None:
            raise ApiError(404, "DRAFT_NOT_FOUND", "Draft was not found.")
        if row["status"] != "draft":
            raise ApiError(
                409, "DRAFT_FINALIZED", "This draft has already been finalized."
            )
        lines = self.connection.execute(
            "SELECT id, position, data FROM invoicing.draft_invoice_line_items "
            "WHERE draft_invoice_id = %s ORDER BY position",
            (draft_id,),
        ).fetchall()
        row["line_items"] = [
            {**line["data"], "id": str(line["id"]), "position": line["position"]}
            for line in lines
        ]
        return row

    def save_draft(self, account, data, issuer_id, *, draft_id=None):
        lines = data.pop("line_items")
        client_id = data.pop("client_id")
        if draft_id is None:
            draft_id = uuid4()
            self.connection.execute(
                "INSERT INTO invoicing.draft_invoices (id, account_id, "
                "issuer_profile_id, client_id, data) VALUES (%s, %s, %s, %s, %s)",
                (draft_id, account, issuer_id, client_id, Jsonb(data)),
            )
        else:
            self.connection.execute(
                "UPDATE invoicing.draft_invoices SET data = %s, client_id = %s, "
                "issuer_profile_id = %s, "
                "revision = revision + 1, updated_at = clock_timestamp() WHERE "
                "account_id = %s AND id = %s",
                (Jsonb(data), client_id, issuer_id, account, draft_id),
            )
            self.connection.execute(
                "DELETE FROM invoicing.draft_invoice_line_items WHERE "
                "draft_invoice_id = %s",
                (draft_id,),
            )
        for position, line in enumerate(lines, 1):
            self.connection.execute(
                "INSERT INTO invoicing.draft_invoice_line_items (id, "
                "draft_invoice_id, position, data) VALUES (%s, %s, %s, %s)",
                (
                    line.get("id") or uuid4(),
                    draft_id,
                    position,
                    Jsonb(
                        {
                            key: value
                            for key, value in line.items()
                            if key not in ("id", "position", "line_total")
                        }
                    ),
                ),
            )
        return self.draft(account, draft_id)

    def delete_draft(self, account, draft_id):
        self.draft(account, draft_id, lock=True)
        self.connection.execute(
            "DELETE FROM invoicing.draft_invoices WHERE account_id = %s AND id = %s",
            (account, draft_id),
        )

    def draft_ids(self, account, page, page_size):
        total = self.connection.execute(
            "SELECT count(*) AS n FROM invoicing.draft_invoices WHERE account_id = "
            "%s AND status = 'draft'",
            (account,),
        ).fetchone()["n"]
        rows = self.connection.execute(
            "SELECT id FROM invoicing.draft_invoices WHERE account_id = %s AND "
            "status = 'draft' ORDER BY updated_at DESC, id LIMIT %s OFFSET %s",
            (account, page_size, (page - 1) * page_size),
        ).fetchall()
        return [row["id"] for row in rows], total

    def replay(self, account, key, fingerprint):
        self.connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (f"invoice-idempotency:{account}:{key}",),
        )
        row = self.connection.execute(
            "SELECT fingerprint, response FROM invoicing.idempotency_keys WHERE "
            "account_id = %s AND key = %s",
            (account, key),
        ).fetchone()
        if row and row["fingerprint"] != fingerprint:
            raise ApiError(
                409, "IDEMPOTENCY_KEY_REUSED", "Use a new key for a different command."
            )
        return row["response"] if row else None

    def remember(self, account, key, fingerprint, response):
        self.connection.execute(
            "INSERT INTO invoicing.idempotency_keys (account_id, key, fingerprint, "
            "response) VALUES (%s, %s, %s, %s)",
            (account, key, fingerprint, Jsonb(response)),
        )

    def next_number(self, issuer_id, financial_year):
        return self.connection.execute(
            "INSERT INTO invoicing.invoice_sequences (issuer_profile_id, "
            "financial_year, last_number) "
            "VALUES (%s, %s, 1) ON CONFLICT (issuer_profile_id, financial_year) "
            "DO UPDATE SET last_number = invoicing.invoice_sequences.last_number + "
            "1 RETURNING last_number",
            (issuer_id, financial_year),
        ).fetchone()["last_number"]

    def issue(self, account, draft_id, invoice):
        self.connection.execute(
            "INSERT INTO invoicing.invoices (id, account_id, issuer_profile_id, "
            "client_id, financial_year, "
            "invoice_number, currency, issue_date, grand_total, data) VALUES (%s, "
            "%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                invoice["id"],
                account,
                invoice["issuer_profile_id"],
                invoice["client_id"],
                invoice["financial_year"],
                invoice["invoice_number"],
                invoice["currency"],
                invoice["issue_date"],
                invoice["grand_total"],
                Jsonb(
                    {
                        key: value
                        for key, value in invoice.items()
                        if key not in ("line_items", "payment_status", "paid_date")
                    }
                ),
            ),
        )
        for line in invoice["line_items"]:
            self.connection.execute(
                "INSERT INTO invoicing.invoice_line_items (id, invoice_id, "
                "position, data) VALUES (%s, %s, %s, %s)",
                (line["id"], invoice["id"], line["position"], Jsonb(line)),
            )
        self.connection.execute(
            "UPDATE invoicing.draft_invoices SET status = 'finalized', updated_at ="
            " clock_timestamp() WHERE account_id = %s AND id = %s",
            (account, draft_id),
        )

    def invoice(self, account, invoice_id, *, lock=False):
        row = self.connection.execute(
            "SELECT * FROM invoicing.invoices WHERE account_id = %s AND id = %s"
            + (" FOR UPDATE" if lock else ""),
            (account, invoice_id),
        ).fetchone()
        if row is None:
            raise ApiError(404, "INVOICE_NOT_FOUND", "Invoice was not found.")
        lines = self.connection.execute(
            "SELECT data FROM invoicing.invoice_line_items WHERE invoice_id = %s "
            "ORDER BY position",
            (invoice_id,),
        ).fetchall()
        return {
            **row["data"],
            "line_items": [line["data"] for line in lines],
            "payment_status": row["payment_status"],
            "paid_date": row["paid_date"],
        }

    def payment(self, account, invoice_id, paid_date):
        row = self.connection.execute(
            "UPDATE invoicing.invoices SET payment_status = %s, paid_date = %s "
            "WHERE account_id = %s AND id = %s "
            "RETURNING id AS invoice_id, payment_status, paid_date",
            ("paid" if paid_date else "unpaid", paid_date, account, invoice_id),
        ).fetchone()
        if row is None:
            raise ApiError(404, "INVOICE_NOT_FOUND", "Invoice was not found.")
        return row

    @staticmethod
    def filters(account, filters):
        where = "i.account_id = %s AND (%s::date IS NULL OR i.issue_date >= %s::date) "
        where += "AND (%s::date IS NULL OR i.issue_date <= %s::date) "
        where += "AND (%s::text IS NULL OR i.payment_status = %s) "
        where += "AND (%s::uuid IS NULL OR i.client_id = %s::uuid) "
        where += "AND (%s::text IS NULL OR i.currency = %s) "
        where += (
            "AND (%s = '' OR "
            "strpos(lower(i.data->'client_snapshot'->>'name'), lower(%s)) > 0 "
        )
        where += "OR strpos(i.data->>'invoice_number_display', %s) > 0)"
        parameters = (
            account,
            filters.from_date,
            filters.from_date,
            filters.to_date,
            filters.to_date,
            filters.payment_status,
            filters.payment_status,
            filters.client_id,
            filters.client_id,
            filters.currency,
            filters.currency,
            filters.search,
            filters.search,
            filters.search,
        )
        return where, parameters

    def invoice_ids(self, account, filters):
        where, parameters = self.filters(account, filters)
        total = self.connection.execute(
            "SELECT count(*) AS n FROM invoicing.invoices i WHERE " + where, parameters
        ).fetchone()["n"]
        orders = {
            "issue_date": "i.issue_date ASC",
            "-issue_date": "i.issue_date DESC",
            "invoice_number": "i.invoice_number ASC",
            "-invoice_number": "i.invoice_number DESC",
            "amount": "i.grand_total ASC",
            "-amount": "i.grand_total DESC",
            "-finalized_at": "i.data->>'finalized_at' DESC",
        }
        query = sql.SQL(
            "SELECT i.id FROM invoicing.invoices i WHERE "
            + where
            + " ORDER BY {}, i.id LIMIT %s OFFSET %s"
        ).format(sql.SQL(orders[filters.sort]))
        rows = self.connection.execute(
            query,
            (*parameters, filters.page_size, (filters.page - 1) * filters.page_size),
        ).fetchall()
        return [row["id"] for row in rows], total

    def report_rows(self, account, filters):
        where, parameters = self.filters(account, filters)
        return self.connection.execute(
            "SELECT i.currency, i.grand_total, i.payment_status, i.client_id, "
            "(SELECT count(*) FROM invoicing.invoice_line_items l WHERE "
            "l.invoice_id = i.id) AS services "
            "FROM invoicing.invoices i WHERE " + where,
            parameters,
        ).fetchall()

    def require_client(self, account, client_id):
        row = self.connection.execute(
            "SELECT id FROM invoicing.clients WHERE account_id = %s AND id = %s",
            (account, client_id),
        ).fetchone()
        if not row:
            raise ApiError(404, "CLIENT_NOT_FOUND", "Client was not found.")
