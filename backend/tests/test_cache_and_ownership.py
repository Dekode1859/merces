from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.auth import Identity
from app.cache import TTLCache


def test_cache_expiry_and_capacity():
    now = [0]
    cache = TTLCache(ttl=10, capacity=2, clock=lambda: now[0])
    cache.put(("A", "/me"), "private A")
    cache.put(("B", "/me"), "private B")
    assert cache.get(("A", "/me")) == "private A"
    cache.put(("C", "/me"), "private C")
    assert cache.get(("B", "/me")) is None
    now[0] = 10
    assert cache.get(("A", "/me")) is None


def test_response_cache_verifies_auth_and_tracks_remote_commits(
    profile_api, request, monkeypatch
):
    if request.config.getoption("--data-backend") != "rest":
        pytest.skip("Hosted REST response caching only.")
    app, token = profile_api
    owner = {"Authorization": f"Bearer {token()}"}
    other = {"Authorization": f"Bearer {token()}"}
    calls = []
    original = app.state.accounts.client

    def read(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(app.state.accounts, "client", read)
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/clients", headers=owner, json={"display_name": "Before"}
        ).json()
        path = f"/api/v1/clients/{created['id']}"
        first = client.get(path, headers=owner)
        assert first.headers["Cache-Control"] == "private, no-store"
        assert client.get(path, headers=owner).json() == first.json()
        assert len(calls) == 1
        assert client.get(path).status_code == 401
        assert (
            client.get(path, headers={"Authorization": "Bearer invalid"}).status_code
            == 401
        )
        assert client.get(path, headers=other).status_code == 404
        client.patch(path, headers=owner, json={"display_name": "After"})
        assert client.get(path, headers=owner).json()["display_name"] == "After"
        # Simulate a second API process writing through a separate store/cache.
        from app.record_repositories import RecordWorkspace
        from app.supabase_rest import RestStore

        store = RestStore("https://unused.supabase.co", "unused")
        store.api = app.state.accounts.store.api
        RecordWorkspace(store).client(
            created["account_id"], created["id"], {"display_name": "Other worker"}
        )
        assert client.get(path, headers=owner).json()["display_name"] == "Other worker"
        client.delete(path, headers=owner)
        assert client.get(path, headers=owner).status_code == 404


def test_non_uuid_oidc_subject_and_email_change_preserve_account(rest_store):
    from app.record_repositories import RecordWorkspace

    subject = "immutable-subject/" + uuid4().hex
    first = rest_store.resolve_account(
        Identity("https://issuer.test", subject, "old@example.com")
    )
    repo = RecordWorkspace(rest_store)
    customer = repo.create_client(first, {"display_name": "Owned permanently"})
    changed = rest_store.resolve_account(
        Identity("https://issuer.test", subject, "new@example.com")
    )
    assert changed == first
    assert repo.account(first)["email"] == "new@example.com"
    assert repo.client(changed, customer["id"])["display_name"] == "Owned permanently"
    different = rest_store.resolve_account(
        Identity("https://other-issuer.test", subject, "new@example.com")
    )
    assert different != first


def test_every_user_table_has_same_account_foreign_key(database_url):
    tables = [
        "accounts",
        "settings_profiles",
        "issuer_profiles",
        "tax_profiles",
        "clients",
        "draft_invoices",
        "draft_invoice_line_items",
        "invoices",
        "invoice_line_items",
        "invoice_sequences",
        "idempotency_keys",
        "assets",
    ]
    with psycopg.connect(database_url) as c:
        for table in tables[1:]:
            column = c.execute(
                "SELECT is_nullable FROM information_schema.columns WHERE "
                "table_schema='public' AND table_name=%s AND column_name='account_id'",
                (table,),
            ).fetchone()
            assert column == ("NO",), table
            references = c.execute(
                "SELECT count(*) FROM pg_constraint WHERE contype='f' "
                "AND conrelid=%s::regclass AND confrelid='public.accounts'::regclass",
                (f"public.{table}",),
            ).fetchone()[0]
            assert references > 0, table


def test_currency_configuration_and_filtering_are_rejected(profile_api):
    app, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(app) as client:
        for method, path, body in [
            ("PATCH", "/settings", {"currency": "USD"}),
            ("POST", "/drafts", {"currency": "INR"}),
            ("GET", "/invoices?currency=USD", None),
        ]:
            assert (
                client.request(
                    method, "/api/v1" + path, headers=headers, json=body
                ).status_code
                == 422
            )
        assert "currency" not in client.get("/api/v1/settings", headers=headers).json()


@pytest.mark.parametrize("database_url", ["empty"], indirect=True)
def test_migration_refuses_to_relabel_foreign_issued_invoices(database_url):
    migrations = sorted(Path("supabase/migrations").glob("*.sql"))
    account, issuer, customer, invoice = [uuid4() for _ in range(4)]
    with psycopg.connect(database_url) as c:
        for migration in migrations[:3]:
            c.execute(migration.read_text())
        c.execute(
            "INSERT INTO public.accounts(id,identity_issuer,identity_subject) "
            "VALUES(%s,'test','subject')",
            (account,),
        )
        c.execute(
            "INSERT INTO public.issuer_profiles(id,account_id,data) VALUES(%s,%s,'{}')",
            (issuer, account),
        )
        c.execute(
            "INSERT INTO public.clients(id,account_id,data) VALUES(%s,%s,'{}')",
            (customer, account),
        )
        c.execute(
            "INSERT INTO public.invoices(id,account_id,issuer_profile_id,client_id,"
            "financial_year,invoice_number,currency,issue_date,grand_total,data) "
            "VALUES(%s,%s,%s,%s,'2026-27',1,'USD','2026-11-03',202,'{}')",
            (invoice, account, issuer, customer),
        )
    with psycopg.connect(database_url) as c:
        with pytest.raises(psycopg.errors.RaiseException, match="Non-INR invoices"):
            with c.transaction():
                c.execute(migrations[3].read_text())
        assert c.execute(
            "SELECT currency,grand_total FROM public.invoices WHERE id=%s", (invoice,)
        ).fetchone() == ("USD", 202)


def test_child_rows_cannot_reference_another_accounts_parent(database_url):
    a, b, draft = uuid4(), uuid4(), uuid4()
    with psycopg.connect(database_url) as c:
        c.execute(
            "INSERT INTO public.accounts(id,identity_issuer,identity_subject) "
            "VALUES(%s,'test','a'),(%s,'test','b')",
            (a, b),
        )
        c.execute(
            "INSERT INTO public.draft_invoices(id,account_id,data) VALUES(%s,%s,'{}')",
            (draft, a),
        )
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            with c.transaction():
                c.execute(
                    "INSERT INTO public.draft_invoice_line_items(id,account_id,"
                    "draft_invoice_id,position,data) VALUES(%s,%s,%s,1,'{}')",
                    (uuid4(), b, draft),
                )
