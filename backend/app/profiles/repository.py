from typing import Protocol
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from app.assets import AssetRepository
from app.database import PostgresDatabase, document_record


class Profiles(Protocol):
    def get(self, account: UUID) -> dict | None: ...
    def replace(self, account: UUID, data: dict) -> dict: ...
    def patch(self, account: UUID, changes: dict) -> dict | None: ...


class PostgresProfiles:
    def __init__(self, database: PostgresDatabase):
        self.database = database

    def get(self, account: UUID) -> dict | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT p.*, t.id AS tax_profile_id FROM invoicing.issuer_profiles p "
                "LEFT JOIN invoicing.tax_profiles t ON t.issuer_profile_id = p.id "
                "WHERE p.account_id = %s",
                (account,),
            ).fetchone()
            return document_record(row) if row else None

    def replace(self, account: UUID, data: dict) -> dict:
        with self.database.connect() as connection:
            AssetRepository.validate_branding(connection, account, data["branding"])
            row = connection.execute(
                """
                INSERT INTO invoicing.issuer_profiles (id, account_id, data)
                VALUES (%s, %s, %s)
                ON CONFLICT (account_id) DO UPDATE
                SET data = EXCLUDED.data, updated_at = clock_timestamp()
                RETURNING *
                """,
                (uuid4(), account, Jsonb(data)),
            ).fetchone()
            tax = connection.execute(
                "SELECT id FROM invoicing.tax_profiles WHERE issuer_profile_id = %s",
                (row["id"],),
            ).fetchone()
            row["tax_profile_id"] = tax["id"] if tax else None
            return document_record(row)

    def patch(self, account: UUID, changes: dict) -> dict | None:
        if not changes:
            return self.get(account)
        with self.database.connect() as connection:
            if "branding" in changes:
                AssetRepository.validate_branding(
                    connection, account, changes["branding"]
                )
            row = connection.execute(
                """
                UPDATE invoicing.issuer_profiles
                SET data = data || %s, updated_at = clock_timestamp()
                WHERE account_id = %s
                RETURNING *
                """,
                (Jsonb(changes), account),
            ).fetchone()
            if row:
                tax = connection.execute(
                    "SELECT id FROM invoicing.tax_profiles WHERE issuer_profile_id "
                    "= %s",
                    (row["id"],),
                ).fetchone()
                row["tax_profile_id"] = tax["id"] if tax else None
            return document_record(row) if row else None
