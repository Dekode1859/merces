import os
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.migrate import migrate


def test_migration_command_without_sql_configuration_does_not_connect():
    environment = {
        key: value for key, value in os.environ.items() if key != "DATABASE_URL"
    }
    result = subprocess.run(
        [sys.executable, "-m", "app.migrate"],
        env=environment,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert "SQL migrations not run: DATABASE_URL is unset" in result.stdout
    assert "Applied" not in result.stdout


@pytest.mark.parametrize("database_url", ["empty"], indirect=True)
def test_clean_database_can_be_migrated_and_second_run_is_a_noop(
    database_url, identity_provider
):
    environment = {**os.environ, "DATABASE_URL": database_url}
    command = [sys.executable, "-m", "app.migrate"]
    first = subprocess.run(
        command, env=environment, capture_output=True, text=True, timeout=20
    )
    assert first.returncode == 0, first.stderr
    assert "Applied 1 migration(s)" in first.stdout
    second = subprocess.run(
        command, env=environment, capture_output=True, text=True, timeout=20
    )
    assert second.returncode == 0, second.stderr
    assert "Applied 0 migration(s)" in second.stdout
    url, token = identity_provider
    with TestClient(create_app(database_url=database_url, supabase_url=url)) as client:
        headers = {"Authorization": f"Bearer {token()}"}
        assert client.get("/api/v1/me", headers=headers).status_code == 200
        assert (
            client.post("/api/v1/drafts", json={}, headers=headers).status_code == 201
        )


@pytest.mark.parametrize("database_url", ["empty"], indirect=True)
def test_custom_schema_provisions_without_touching_other_applications(database_url):
    with psycopg.connect(database_url) as connection:
        connection.execute("""
            CREATE TABLE public.accounts (marker text);
            INSERT INTO public.accounts VALUES ('public preserved');
            CREATE SCHEMA mantis;
            CREATE TABLE mantis.accounts (marker text);
            INSERT INTO mantis.accounts VALUES ('mantis preserved');
        """)
    assert migrate(database_url, "merces") == 1
    assert migrate(database_url, "merces") == 0
    assert migrate(database_url, "merces_staging") == 1
    with psycopg.connect(database_url) as connection:
        for schema in ("public", "mantis"):
            assert (
                connection.execute(
                    psycopg.sql.SQL("SELECT marker FROM {}.accounts").format(
                        psycopg.sql.Identifier(schema)
                    )
                ).fetchone()[0]
                == f"{schema} preserved"
            )
        tables = connection.execute(
            "SELECT relrowsecurity FROM pg_class c JOIN pg_namespace n "
            "ON n.oid=c.relnamespace WHERE n.nspname='merces' AND c.relkind='r'"
        ).fetchall()
        assert len(tables) == 15  # 14 application tables and the denied ledger.
        assert all(row[0] for row in tables)
        assert (
            connection.execute(
                "SELECT count(*) FROM pg_proc WHERE pronamespace='merces'::regnamespace"
            ).fetchone()[0]
            == 7
        )
        for schema in ("merces", "merces_staging"):
            assert (
                connection.execute(
                    psycopg.sql.SQL("SELECT count(*) FROM {}.accounts").format(
                        psycopg.sql.Identifier(schema)
                    )
                ).fetchone()[0]
                == 0
            )


@pytest.mark.parametrize("database_url", ["empty"], indirect=True)
def test_custom_schema_refuses_existing_objects_and_modified_ledger(database_url):
    with psycopg.connect(database_url) as connection:
        connection.execute("CREATE SCHEMA merces; CREATE TABLE merces.accounts(id int)")
    with pytest.raises(psycopg.errors.DuplicateTable):
        migrate(database_url, "merces")
    with psycopg.connect(database_url) as connection:
        assert (
            connection.execute(
                "SELECT to_regclass('merces.merces_schema_migrations')"
            ).fetchone()[0]
            is None
        )
    assert migrate(database_url, "merces_staging") == 1
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "UPDATE merces_staging.merces_schema_migrations SET checksum='modified'"
        )
    with pytest.raises(RuntimeError, match="Applied migration changed"):
        migrate(database_url, "merces_staging")


@pytest.mark.parametrize("database_url", ["empty"], indirect=True)
def test_later_schema_migrations_use_the_same_configured_schema(
    database_url, tmp_path, monkeypatch
):
    import app.migrate as migration_module

    source = Path(migration_module.__file__).resolve().parent.parent / "supabase"
    destination = tmp_path / "supabase" / "migrations"
    destination.mkdir(parents=True)
    for path in (source / "migrations").glob("*.sql"):
        (destination / path.name).write_text(path.read_text(), encoding="utf-8")
    monkeypatch.setattr(migration_module, "__file__", str(tmp_path / "app/migrate.py"))
    assert migrate(database_url, "merces") == 1
    assert migrate(database_url, "merces_staging") == 1
    # Synthetic future migration: the same file must target each selected schema.
    (tmp_path / "supabase/migrations/99990101000000_probe.sql").write_text(
        "CREATE TABLE {{schema}}.migration_probe(marker text)", encoding="utf-8"
    )
    for schema in ("merces", "merces_staging"):
        assert migrate(database_url, schema) == 1
        assert migrate(database_url, schema) == 0
        with psycopg.connect(database_url) as connection:
            assert (
                connection.execute(
                    "SELECT to_regclass(%s)", (schema + ".migration_probe",)
                ).fetchone()[0]
                is not None
            )
