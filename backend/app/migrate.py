"""Initialize and migrate the configured application schema explicitly."""

import os
from hashlib import sha256
from pathlib import Path

import psycopg
from psycopg import sql

from app.supabase_config import configured_schema, schema_name


def migrate(database_url: str, schema: str | None = None) -> int:
    schema = configured_schema() if schema is None else schema_name(schema)
    directory = Path(__file__).resolve().parent.parent / "supabase" / "migrations"
    migrations = sorted(directory.glob("*.sql"))
    if not migrations:
        raise RuntimeError("No SQL migrations were packaged with the application.")
    count = 0
    with psycopg.connect(database_url, connect_timeout=10) as connection:
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (f"{schema}:migrations",),
        )
        identifier = sql.Identifier(schema)
        ledger = sql.Identifier(schema, "merces_schema_migrations")
        connection.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(identifier))
        connection.execute(
            sql.SQL("REVOKE ALL ON SCHEMA {} FROM PUBLIC").format(identifier)
        )
        connection.execute(
            sql.SQL(
                "CREATE TABLE IF NOT EXISTS {} "
                "(name text PRIMARY KEY, checksum text NOT NULL, "
                "applied_at timestamptz NOT NULL DEFAULT clock_timestamp())"
            ).format(ledger)
        )
        connection.execute(
            sql.SQL(
                "ALTER TABLE {} ENABLE ROW LEVEL SECURITY; REVOKE ALL ON {} FROM PUBLIC"
            ).format(ledger, ledger)
        )
        for role in ("anon", "authenticated", "service_role"):
            if connection.execute(
                "SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)
            ).fetchone():
                connection.execute(
                    sql.SQL("REVOKE ALL ON {} FROM {}").format(
                        ledger, sql.Identifier(role)
                    )
                )
        for path in migrations:
            source = path.read_text(encoding="utf-8")
            checksum = sha256(source.encode()).hexdigest()
            previous = connection.execute(
                sql.SQL("SELECT checksum FROM {} WHERE name = %s").format(ledger),
                (path.name,),
            ).fetchone()
            if previous:
                if previous[0] != checksum:
                    raise RuntimeError(f"Applied migration changed: {path.name}")
                continue
            connection.execute(
                source.replace("{{schema}}", identifier.as_string(connection))
            )
            connection.execute(
                sql.SQL("INSERT INTO {} (name, checksum) VALUES (%s, %s)").format(
                    ledger
                ),
                (path.name, checksum),
            )
            count += 1
    return count


if __name__ == "__main__":
    url = os.environ.get("DATABASE_URL")
    if not url:
        print(
            "SQL migrations not run: DATABASE_URL is unset. "
            "Apply SQL manually or configure it explicitly."
        )
    else:
        print(f"Applied {migrate(url)} migration(s).")
