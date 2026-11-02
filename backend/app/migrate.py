"""Apply the checked-in SQL migrations once; never migrate inside API requests."""

import os
from hashlib import sha256
from pathlib import Path

import psycopg


def migrate(database_url: str) -> int:
    directory = Path(__file__).resolve().parent.parent / "supabase" / "migrations"
    migrations = sorted(directory.glob("*.sql"))
    if not migrations:
        raise RuntimeError("No SQL migrations were packaged with the application.")
    count = 0
    with psycopg.connect(database_url, connect_timeout=10) as connection:
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended('invoicing:migrations', 0))"
        )
        connection.execute("CREATE SCHEMA IF NOT EXISTS invoicing_migrations")
        connection.execute("REVOKE ALL ON SCHEMA invoicing_migrations FROM PUBLIC")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS invoicing_migrations.applied "
            "(name text PRIMARY KEY, checksum text NOT NULL, "
            "applied_at timestamptz NOT NULL DEFAULT clock_timestamp())"
        )
        for path in migrations:
            source = path.read_text(encoding="utf-8")
            checksum = sha256(source.encode()).hexdigest()
            previous = connection.execute(
                "SELECT checksum FROM invoicing_migrations.applied WHERE name = %s",
                (path.name,),
            ).fetchone()
            if previous:
                if previous[0] != checksum:
                    raise RuntimeError(f"Applied migration changed: {path.name}")
                continue
            connection.execute(source)
            connection.execute(
                "INSERT INTO invoicing_migrations.applied (name, checksum) "
                "VALUES (%s, %s)",
                (path.name, checksum),
            )
            count += 1
    return count


if __name__ == "__main__":
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("Set DATABASE_URL before running migrations.")
    print(f"Applied {migrate(url)} migration(s).")
