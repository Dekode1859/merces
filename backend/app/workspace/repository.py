from uuid import UUID, uuid4

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from app.auth import Identity
from app.database import PostgresDatabase, document_record
from app.errors import ApiError, FieldError
from app.invoices.calculations import money
from app.workspace.schemas import ClientInput, SettingsPatch, TaxProfileInput


class WorkspaceRepository:
    def __init__(self, database: PostgresDatabase):
        self.database = database

    def resolve_account(self, identity: Identity) -> UUID:
        with self.database.connect() as connection:
            account = connection.execute(
                """
                INSERT INTO invoicing.accounts
                    (id, identity_issuer, identity_subject, email)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (identity_issuer, identity_subject)
                DO UPDATE SET email = EXCLUDED.email
                RETURNING id
                """,
                (uuid4(), identity.issuer, identity.subject, identity.email),
            ).fetchone()["id"]
            connection.execute(
                "INSERT INTO invoicing.settings_profiles (id, account_id) VALUES "
                "(%s, %s) "
                "ON CONFLICT (account_id) DO NOTHING",
                (uuid4(), account),
            )
            return account

    def account(self, account: UUID, changes: dict | None = None) -> dict:
        with self.database.connect() as connection:
            if changes:
                connection.execute(
                    "UPDATE invoicing.accounts SET display_name = %s, "
                    "updated_at = clock_timestamp() WHERE id = %s",
                    (changes["display_name"], account),
                )
            return connection.execute(
                "SELECT a.id, a.email, a.display_name, a.status, a.created_at, "
                "a.updated_at, s.id AS settings_profile_id FROM invoicing.accounts a "
                "JOIN invoicing.settings_profiles s ON s.account_id = a.id "
                "WHERE a.id = %s",
                (account,),
            ).fetchone()

    def settings(self, account: UUID, changes: dict | None = None) -> dict:
        with self.database.connect() as connection:
            if changes:
                connection.execute(
                    "UPDATE invoicing.settings_profiles SET data = data || %s, "
                    "updated_at = clock_timestamp() WHERE account_id = %s",
                    (Jsonb(changes), account),
                )
            row = connection.execute(
                "SELECT * FROM invoicing.settings_profiles WHERE account_id = %s",
                (account,),
            ).fetchone()
            return {**SettingsPatch().model_dump(), **document_record(row)}

    def tax_profile(self, account: UUID, changes: dict | None = None, *, patch=False):
        with self.database.connect() as connection:
            issuer = connection.execute(
                "SELECT id FROM invoicing.issuer_profiles WHERE account_id = %s FOR"
                " UPDATE",
                (account,),
            ).fetchone()
            if not issuer:
                raise ApiError(
                    404, "ISSUER_PROFILE_NOT_FOUND", "Set up a billing profile first."
                )
            row = connection.execute(
                "SELECT * FROM invoicing.tax_profiles WHERE issuer_profile_id = %s",
                (issuer["id"],),
            ).fetchone()
            if changes is not None:
                if patch and not row:
                    raise ApiError(
                        404, "TAX_PROFILE_NOT_FOUND", "Tax profile is not set up."
                    )
                data = {**(row["data"] if patch else {}), **changes}
                data = TaxProfileInput.model_validate(data).model_dump(mode="json")
                if data["gst"]["registered"] and not data["gst"]["gstin"]:
                    raise ApiError(
                        422,
                        "VALIDATION_ERROR",
                        "Supply the registered GSTIN.",
                        [
                            FieldError(
                                path="gst.gstin",
                                code="REQUIRED",
                                message="GSTIN cannot be blank.",
                            )
                        ],
                    )
                if data["gst"]["registered"] != (
                    data["tax_registration_type"] == "gst_registered"
                ):
                    raise ApiError(
                        422,
                        "VALIDATION_ERROR",
                        "GST registration fields disagree.",
                        [
                            FieldError(
                                path="tax_registration_type",
                                code="INCONSISTENT",
                                message="Match GST registration status.",
                            )
                        ],
                    )
                row = connection.execute(
                    "INSERT INTO invoicing.tax_profiles (id, issuer_profile_id, data) "
                    "VALUES (%s, %s, %s) ON CONFLICT (issuer_profile_id) DO UPDATE "
                    "SET data = EXCLUDED.data, updated_at = clock_timestamp() "
                    "RETURNING *",
                    (uuid4(), issuer["id"], Jsonb(data)),
                ).fetchone()
            if not row:
                raise ApiError(
                    404, "TAX_PROFILE_NOT_FOUND", "Tax profile is not set up."
                )
            return {
                **row["data"],
                **{
                    key: row[key]
                    for key in ("id", "issuer_profile_id", "created_at", "updated_at")
                },
            }

    def client_record(self, row):
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT currency, count(*) AS invoice_count, max(issue_date) AS "
                "last_invoice_date, "
                "sum(grand_total) AS billed_amount, "
                "COALESCE(sum(grand_total) FILTER (WHERE payment_status = 'paid'), "
                "0) AS paid_amount, "
                "COALESCE(sum(grand_total) FILTER (WHERE payment_status = "
                "'unpaid'), 0) AS unpaid_amount "
                "FROM invoicing.invoices WHERE account_id = %s AND client_id = %s "
                "GROUP BY currency ORDER BY currency",
                (row["account_id"], row["id"]),
            ).fetchall()
        metrics = {
            "invoice_count": sum(item["invoice_count"] for item in rows),
            "last_invoice_date": max(
                (item["last_invoice_date"] for item in rows), default=None
            ),
            "currencies": [
                {
                    "currency": item["currency"],
                    "invoice_count": item["invoice_count"],
                    **{
                        key: money(item[key])
                        for key in ("billed_amount", "paid_amount", "unpaid_amount")
                    },
                }
                for item in rows
            ],
        }
        return {
            **row["data"],
            "metrics": metrics,
            **{
                key: row[key]
                for key in (
                    "id",
                    "account_id",
                    "status",
                    "archived_at",
                    "created_at",
                    "updated_at",
                )
            },
        }

    def create_client(self, account: UUID, data: dict):
        if not data["display_name"]:
            raise ApiError(
                422,
                "VALIDATION_ERROR",
                "Client name is required.",
                [
                    FieldError(
                        path="display_name",
                        code="REQUIRED",
                        message="Enter a client name.",
                    )
                ],
            )
        with self.database.connect() as connection:
            row = connection.execute(
                "INSERT INTO invoicing.clients (id, account_id, data) VALUES (%s, "
                "%s, %s) RETURNING *",
                (uuid4(), account, Jsonb(data)),
            ).fetchone()
            return self.client_record(row)

    def client(self, account: UUID, client_id: UUID, changes: dict | None = None):
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM invoicing.clients WHERE account_id = %s AND id = %s "
                "FOR UPDATE",
                (account, client_id),
            ).fetchone()
            if not row:
                raise ApiError(404, "CLIENT_NOT_FOUND", "Client was not found.")
            if changes:
                merged = ClientInput.model_validate(
                    {**row["data"], **changes}
                ).model_dump(mode="json")
                row = connection.execute(
                    "UPDATE invoicing.clients SET data = %s, updated_at = "
                    "clock_timestamp() "
                    "WHERE account_id = %s AND id = %s RETURNING *",
                    (Jsonb(merged), account, client_id),
                ).fetchone()
            return self.client_record(row)

    def client_state(self, account: UUID, client_id: UUID, *, archive: bool):
        with self.database.connect() as connection:
            row = connection.execute(
                "UPDATE invoicing.clients SET status = %s, archived_at = "
                "CASE WHEN %s THEN COALESCE(archived_at, clock_timestamp()) ELSE "
                "NULL END, "
                "updated_at = clock_timestamp() WHERE account_id = %s AND id = %s "
                "RETURNING *",
                ("archived" if archive else "active", archive, account, client_id),
            ).fetchone()
            if not row:
                raise ApiError(404, "CLIENT_NOT_FOUND", "Client was not found.")
            return self.client_record(row)

    def delete_client(self, account: UUID, client_id: UUID):
        try:
            with self.database.connect() as connection:
                deleted = connection.execute(
                    "DELETE FROM invoicing.clients WHERE account_id = %s AND id = "
                    "%s RETURNING id",
                    (account, client_id),
                ).fetchone()
                if not deleted:
                    raise ApiError(404, "CLIENT_NOT_FOUND", "Client was not found.")
        except psycopg.errors.ForeignKeyViolation as error:
            raise ApiError(
                409,
                "CLIENT_HAS_INVOICE_HISTORY",
                "Archive clients with issued invoices.",
            ) from error

    def clients(self, account: UUID, *, status, search, sort, page, page_size):
        orders = {
            "display_name": "data->>'display_name' ASC, id",
            "-display_name": "data->>'display_name' DESC, id",
            "created_at": "created_at ASC, id",
            "-created_at": "created_at DESC, id",
        }
        where = "account_id = %s AND (%s = 'all' OR status = %s) AND "
        where += "(%s = '' OR strpos(lower(data->>'display_name'), lower(%s)) > 0 "
        where += (
            "OR strpos(lower(COALESCE(data->'contact'->>'email', '')), lower(%s)) > 0)"
        )
        parameters = (account, status, status, search, search, search)
        with self.database.connect() as connection:
            total = connection.execute(
                "SELECT count(*) AS n FROM invoicing.clients WHERE " + where, parameters
            ).fetchone()["n"]
            query = sql.SQL(
                "SELECT * FROM invoicing.clients WHERE "
                + where
                + " ORDER BY {} LIMIT %s OFFSET %s"
            ).format(sql.SQL(orders[sort]))
            rows = connection.execute(
                query, (*parameters, page_size, (page - 1) * page_size)
            ).fetchall()
        return {
            "items": [self.client_record(row) for row in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    def client_summary(self, account: UUID):
        with self.database.connect() as connection:
            counts = connection.execute(
                "SELECT count(*) AS total_clients, count(*) FILTER (WHERE status = "
                "'active') AS active_clients, "
                "count(*) FILTER (WHERE status = 'archived') AS archived_clients "
                "FROM invoicing.clients WHERE account_id = %s",
                (account,),
            ).fetchone()
            counts["served_clients"] = connection.execute(
                "SELECT count(DISTINCT client_id) AS n FROM invoicing.invoices "
                "WHERE account_id = %s",
                (account,),
            ).fetchone()["n"]
            return counts
