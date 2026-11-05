from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import jwt
import psycopg
import pytest
from fastapi.testclient import TestClient
from test_finalization import new_draft, setup_billing

from app.auth import Identity
from app.errors import ApiError
from app.main import create_app
from app.runtime import Runtime
from app.supabase_rest import RestStore, SupabaseRest


def rest_environment(**changes):
    return {
        "APP_MODE": "development",
        "DATABASE_BACKEND": "supabase-rest",
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_SECRET_KEY": "sb_secret_test",
        "DEV_ACCOUNT_ID": str(uuid4()),
        "DEV_AUTH_SIGNING_KEY": "x" * 48,
        **changes,
    }


def test_rest_runtime_needs_no_sql_connection_or_sqlite_path():
    runtime = Runtime.environment(rest_environment())
    assert runtime.database_backend == "supabase-rest"
    assert runtime.local_path is None
    assert runtime.database_url == ""
    assert "sb_secret_test" not in repr(runtime)
    with TestClient(create_app(runtime=runtime)) as client:
        assert client.get("/api/v1/me").status_code == 401


def test_rest_storage_is_selected_from_project_configuration():
    env = rest_environment()
    env.pop("DATABASE_BACKEND")
    runtime = Runtime.environment(env)
    assert runtime.database_backend == "supabase-rest"
    assert runtime.auth_mode == "development"


def test_incomplete_rest_configuration_does_not_select_local_storage():
    env = rest_environment(SUPABASE_SECRET_KEY="")
    env.pop("DATABASE_BACKEND")
    with pytest.raises(RuntimeError, match="SUPABASE_SECRET_KEY"):
        Runtime.environment(env)


@pytest.mark.parametrize(
    "schema", ["", "Merces", "a,b", "a.b", "auth", "pg_test", "x'", "x\r\ny", "a" * 64]
)
def test_invalid_application_schema_is_rejected(schema):
    with pytest.raises(RuntimeError, match="SUPABASE_SCHEMA"):
        Runtime.environment(rest_environment(SUPABASE_SCHEMA=schema))


def test_legacy_service_role_and_schema_reach_the_runtime_store():
    key = jwt.encode({"role": "service_role"}, "x" * 48, algorithm="HS256")
    runtime = Runtime.environment(
        rest_environment(SUPABASE_SECRET_KEY=key, SUPABASE_SCHEMA="merces")
    )
    with TestClient(create_app(runtime=runtime)) as client:
        api = client.app.state.accounts.store.api
        assert api.key == key
        assert api.schema == "merces"
    anon = jwt.encode({"role": "anon"}, "x" * 48, algorithm="HS256")
    with pytest.raises(RuntimeError, match="service_role"):
        Runtime.environment(rest_environment(SUPABASE_SECRET_KEY=anon))


@pytest.mark.parametrize("schema", ["merces", "merces_staging"])
def test_legacy_headers_select_schema_for_reads_and_rpcs(schema):
    import httpx2

    requests = []

    def reply(request):
        requests.append(request)
        return httpx2.Response(200, json=[])

    api = SupabaseRest("https://selfhosted.example", "legacy-jwt", schema)
    api.client = httpx2.Client(transport=httpx2.MockTransport(reply))
    try:
        api.request("GET", "accounts")
        api.rpc("merces_auth_session", p_hash="x" * 64)
        for request in requests:
            assert request.headers["apikey"] == "legacy-jwt"
            assert request.headers["authorization"] == "Bearer legacy-jwt"
            assert request.headers["accept-profile"] == schema
            assert request.headers["content-profile"] == schema
    finally:
        api.close()


@pytest.mark.parametrize("database_schema", ["merces", "merces_staging"], indirect=True)
def test_real_role_access_and_hosted_preflight(
    rest_gateway, database_url, database_schema, monkeypatch
):
    from datetime import UTC, datetime, timedelta

    import httpx2

    from workflows.supabase import verify_public_access

    with psycopg.connect(database_url) as connection:
        roles = connection.execute(
            "SELECT rolname FROM pg_roles WHERE rolname IN "
            "('anon','authenticated','service_role')"
        ).fetchall()
        assert len(roles) == 3, "Local schema tests require Supabase-style test roles."
        grants = connection.execute(
            "SELECT c.relname, "
            "has_table_privilege('anon',c.oid,'SELECT,INSERT,UPDATE,DELETE'), "
            "has_table_privilege('authenticated',c.oid,'SELECT,INSERT,UPDATE,DELETE'), "
            "has_table_privilege('service_role',c.oid,'SELECT') "
            "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname=%s AND c.relkind='r'",
            (database_schema,),
        ).fetchall()
        assert len(grants) >= 14
        for table, anon, authenticated, service in grants:
            assert not anon and not authenticated
            assert service == (table != "merces_schema_migrations")
        functions = connection.execute(
            "SELECT has_function_privilege('anon',p.oid,'EXECUTE'), "
            "has_function_privilege('authenticated',p.oid,'EXECUTE'), "
            "has_function_privilege('service_role',p.oid,'EXECUTE') "
            "FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace "
            "WHERE n.nspname=%s AND p.proname LIKE 'merces_%%'",
            (database_schema,),
        ).fetchall()
        assert len(functions) == 7
        assert all(row == (False, False, True) for row in functions)
    gateway, _ = rest_gateway

    def key(role):
        return jwt.encode(
            {"role": role, "exp": datetime.now(UTC) + timedelta(minutes=5)},
            "postgrest-isolated-test-signing-key-48-bytes-long",
            algorithm="HS256",
        )

    # Adapt only the native server's missing gateway URL prefix; requests are real.
    def native_api(url, secret, schema):
        api = SupabaseRest(url, secret, schema)
        api.url = gateway + "/"
        return api

    monkeypatch.setattr("workflows.supabase.SupabaseRest", native_api)
    runtime = Runtime(
        "development",
        supabase_url=gateway,
        supabase_secret_key=key("service_role"),
        supabase_schema=database_schema,
    )
    anon_key = key("anon")
    verify_public_access(runtime, anon_key)
    verify_public_access(runtime, key("authenticated"))

    # A gateway rejecting credentials is not evidence of correct database grants.
    original_request = httpx2.Client.request

    def invalid_gateway(client, method, url, **kwargs):
        if kwargs.get("headers", {}).get("apikey") == anon_key:
            return gateway_reply
        return original_request(client, method, url, **kwargs)

    monkeypatch.setattr(httpx2.Client, "request", invalid_gateway)
    for gateway_reply in (
        httpx2.Response(401, json={"message": "Invalid API key"}),
        httpx2.Response(403, text="Forbidden"),
    ):
        with pytest.raises(RuntimeError, match="Expected database permission denial"):
            verify_public_access(runtime, anon_key)


@pytest.mark.parametrize(
    "changes",
    [
        {"SUPABASE_SECRET_KEY": ""},
        {"SUPABASE_SECRET_KEY": "sb_publishable_wrong"},
        {"SUPABASE_URL": "http://example.supabase.co"},
        {"SUPABASE_URL": "https://example.supabase.co/rest/v1"},
        {"SUPABASE_URL": "https://user:password@example.supabase.co"},
        {"DEV_DATABASE_PATH": "unused.sqlite3"},
        {"DEV_ACCOUNT_ID": "invalid"},
        {"APP_MODE": "production"},
    ],
)
def test_rest_runtime_rejects_unsafe_or_ambiguous_configuration(changes):
    with pytest.raises(RuntimeError):
        Runtime.environment(rest_environment(**changes))


def test_secret_header_and_remote_error_redaction(monkeypatch, database_schema):
    import httpx2

    requests = []

    def response(request):
        requests.append(request)
        return httpx2.Response(200, json=[], headers={"Content-Range": "*/0"})

    api = SupabaseRest("https://example.supabase.co", "sb_secret_private")
    api.client = httpx2.Client(transport=httpx2.MockTransport(response))
    api.rows("clients", account_id="eq.owner")
    assert requests[0].headers["apikey"] == "sb_secret_private"
    assert "authorization" not in requests[0].headers
    assert requests[0].headers["accept-profile"] == database_schema
    api.close()
    api.client = httpx2.Client(
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                500, json={"message": "sb_secret_private SQL details"}
            )
        )
    )
    with pytest.raises(ApiError) as error:
        api.rows("clients", account_id="eq.owner")
    assert error.value.status == 503
    assert "private" not in error.value.message
    assert "SQL" not in error.value.message
    api.close()


def test_permanent_development_identities_survive_store_recreation(rest_store):
    from app.development.identity import ISSUER
    from app.record_repositories import RecordWorkspace

    a, b = str(uuid4()), str(uuid4())
    first = rest_store.resolve_account(Identity(ISSUER, a))
    second = rest_store.resolve_account(Identity(ISSUER, b))
    assert str(first) == a
    assert str(second) == b
    repo = RecordWorkspace(rest_store)
    owned = repo.create_client(first, {"display_name": "Permanent A"})
    other = repo.create_client(second, {"display_name": "Permanent B"})
    reloaded = RestStore("https://unused.supabase.co", "unused")
    reloaded.api = rest_store.api
    assert reloaded.resolve_account(Identity(ISSUER, a)) == first
    repo = RecordWorkspace(reloaded)
    assert repo.client(first, owned["id"])["display_name"] == "Permanent A"
    with pytest.raises(ApiError) as error:
        repo.client(second, owned["id"])
    assert error.value.status == 404
    repo.delete_client(first, owned["id"])
    with pytest.raises(ApiError):
        RecordWorkspace(rest_store).client(first, owned["id"])
    assert repo.client(second, other["id"])["display_name"] == "Permanent B"


def test_conflicting_write_commits_nothing(rest_store):
    from app.record_repositories import RecordWorkspace
    from app.supabase_rest import RestTransaction

    account = rest_store.resolve_account(Identity("test", str(uuid4())))
    tx = RestTransaction(rest_store.api)
    settings = tx.require("settings", account)
    settings["locale"] = "hi-IN"
    tx.put("settings", account, settings)
    tx.save_draft(account, {"line_items": [], "client_id": None}, None)
    RecordWorkspace(rest_store).account(account, {"display_name": "Concurrent change"})
    with pytest.raises(ApiError) as error:
        tx.commit()
    assert error.value.code == "CONCURRENT_ACCOUNT_CHANGE"
    with rest_store.transaction() as check:
        assert check.settings(account)["locale"] == "en-IN"
        assert check.records("draft", account) == []


@pytest.mark.parametrize("database_schema", ["merces", "merces_staging"], indirect=True)
def test_full_two_user_verification_workflow_over_http(rest_store, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from workflows.supabase import Verification

    subjects = [str(uuid4()), str(uuid4())]
    runtime = Runtime(
        "development",
        supabase_url="https://native-test.supabase.co",
        subject=subjects[0],
        signing_key="development-test-signing-key" * 2,
        database_backend="supabase-rest",
        supabase_secret_key=jwt.encode(
            {"role": "service_role", "exp": datetime.now(UTC) + timedelta(minutes=5)},
            "postgrest-isolated-test-signing-key-48-bytes-long",
            algorithm="HS256",
        ),
        supabase_schema=rest_store.api.schema,
    )

    def native_app(*, runtime):
        app = create_app(runtime=runtime)
        app.state.accounts.store.api.url = rest_store.api.url
        return app

    monkeypatch.setattr("workflows.supabase.create_app", native_app)
    verification = Verification(runtime, subjects)
    first = verification.run()
    assert first[0][1]["grand_total"] == "101.00"
    assert first[1][1]["grand_total"] == "202.00"
    # Rerunning reuses the permanent samples rather than duplicating invoices.
    second = Verification(runtime, subjects).run()
    assert [r[1]["id"] for r in first] == [r[1]["id"] for r in second]


def test_browser_roles_have_no_implicit_access_and_rls_is_enabled(
    database_url, database_schema
):
    with psycopg.connect(database_url) as connection:
        tables = connection.execute(
            "SELECT relrowsecurity FROM pg_class c JOIN pg_namespace n "
            "ON n.oid=c.relnamespace WHERE n.nspname=%s AND c.relkind='r'",
            (database_schema,),
        ).fetchall()
        assert len(tables) == 15
        assert all(row[0] for row in tables)
        public_functions = connection.execute(
            "SELECT count(*) FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid=p.pronamespace, "
            "LATERAL aclexplode(p.proacl) a WHERE n.nspname=%s "
            "AND p.proname IN ('merces_resolve_account','merces_commit_records') "
            "AND a.grantee=0 AND a.privilege_type='EXECUTE'",
            (database_schema,),
        ).fetchone()[0]
        assert public_functions == 0


def test_concurrent_initial_same_key_returns_one_invoice(profile_api):
    app, token = profile_api
    headers = {
        "Authorization": f"Bearer {token()}",
        "Idempotency-Key": "concurrent-first",
    }
    with TestClient(app) as client:
        _, _, customer = setup_billing(client, headers)
        draft = new_draft(client, headers, customer)

    def issue(_):
        with TestClient(app) as client:
            return client.post(
                f"/api/v1/drafts/{draft['id']}/finalize",
                headers=headers,
                json={"expected_revision": 1},
            )

    with ThreadPoolExecutor(max_workers=4) as pool:
        replies = list(pool.map(issue, range(4)))
    assert all(reply.status_code == 201 for reply in replies), [r.text for r in replies]
    assert all(reply.json() == replies[0].json() for reply in replies)
    with TestClient(app) as client:
        assert client.get("/api/v1/invoices", headers=headers).json()["total"] == 1
