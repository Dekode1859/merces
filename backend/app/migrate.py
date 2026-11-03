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
        if connection.execute(
            "SELECT to_regclass('invoicing_migrations.applied')"
        ).fetchone()[0]:
            connection.execute(
                "ALTER TABLE invoicing_migrations.applied SET SCHEMA public; "
                "ALTER TABLE public.applied RENAME TO merces_schema_migrations; "
                "DROP SCHEMA invoicing_migrations"
            )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS public.merces_schema_migrations "
            "(name text PRIMARY KEY, checksum text NOT NULL, "
            "applied_at timestamptz NOT NULL DEFAULT clock_timestamp())"
        )
        connection.execute(
            "ALTER TABLE public.merces_schema_migrations ENABLE ROW LEVEL SECURITY; "
            "REVOKE ALL ON public.merces_schema_migrations FROM PUBLIC"
        )
        for role in ("anon", "authenticated", "service_role"):
            if connection.execute(
                "SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)
            ).fetchone():
                connection.execute(
                    psycopg.sql.SQL(
                        "REVOKE ALL ON public.merces_schema_migrations FROM {}"
                    ).format(psycopg.sql.Identifier(role))
                )
        for path in migrations:
            source = path.read_text(encoding="utf-8")
            checksum = sha256(source.encode()).hexdigest()
            previous = connection.execute(
                "SELECT checksum FROM public.merces_schema_migrations WHERE name = %s",
                (path.name,),
            ).fetchone()
            if previous:
                if previous[0] != checksum:
                    raise RuntimeError(f"Applied migration changed: {path.name}")
                continue
            connection.execute(source)
            connection.execute(
                "INSERT INTO public.merces_schema_migrations (name, checksum) "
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
