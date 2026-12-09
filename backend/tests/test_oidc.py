from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.oidc import digest
from app.oidc_config import OidcConfig
from app.runtime import Runtime
from workflows.oidc_provider import CLIENT_ID, CLIENT_SECRET, oidc_provider

ORIGIN = "http://127.0.0.1:9009"


@pytest.fixture
def oidc_api(tmp_path):
    with oidc_provider() as provider:
        config = OidcConfig(
            provider.url,
            CLIENT_ID,
            CLIENT_SECRET,
            ORIGIN + "/api/auth/callback",
            ORIGIN,
            secure=False,
        )
        provider.redirects.add(config.redirect_uri)
        runtime = Runtime(
            "development",
            local_path=tmp_path / "oidc.sqlite3",
            auth_mode="oidc",
            oidc=config,
        )
        app = create_app(runtime=runtime)
        yield app, provider, runtime


def login(client, provider):
    start = client.get("/api/auth/login", follow_redirects=False)
    assert start.status_code == 303, start.text
    query = {
        k: v[0] for k, v in parse_qs(urlsplit(start.headers["location"]).query).items()
    }
    assert query["code_challenge_method"] == "S256"
    assert query["nonce"] and query["state"]
    callback = provider.authorize(query)
    result = client.get(callback, follow_redirects=False)
    return result, callback


def csrf(client):
    info = client.get("/api/auth/session").json()
    assert info["authenticated"]
    return {"Origin": ORIGIN, "X-CSRF-Token": info["csrf_token"]}


@pytest.mark.parametrize(
    "endpoint,data,expected",
    [
        ("tax-profile", {"pan": "wrong"}, "ABCDE1234F"),
        ("tax-profile", {"gst": {"gstin": "wrong"}}, "15-character GSTIN"),
        ("tax-profile", {"gst": {"default_tax_rate": "101"}}, "0 to 100"),
        ("issuer-profile", {"billing_address": {"country": "India"}}, "two-letter"),
    ],
)
def test_profile_format_errors_explain_the_format_without_patterns(
    oidc_api, endpoint, data, expected
):
    app, provider, _ = oidc_api
    with TestClient(app, base_url=ORIGIN) as client:
        login(client, provider)
        response = client.put(f"/api/v1/{endpoint}", headers=csrf(client), json=data)
        assert response.status_code == 422
        message = response.json()["errors"][0]["message"]
        assert expected in message
        assert "pattern" not in message.lower()
        assert "^" not in message and "$" not in message


def test_login_restore_logout_and_replay(oidc_api):
    app, provider, runtime = oidc_api
    with TestClient(app, base_url=ORIGIN) as client:
        assert client.get("/api/auth/session").json() == {"authenticated": False}
        assert client.get("/api/v1/me").status_code == 401
        response, callback = login(client, provider)
        assert response.headers["location"] == ORIGIN + "/#/home"
        cookie = response.headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=lax" in cookie
        assert "id_token" not in cookie and "access_token" not in cookie
        assert response.headers["cache-control"] == "private, no-store"
        account = client.get("/api/v1/me").json()
        assert account["email"] == "alice@example.com"
        assert account["display_name"] == "Alice"
        assert account["id"] != provider.subject
        headers = csrf(client)
        created = client.post(
            "/api/v1/clients", headers=headers, json={"display_name": "Alice private"}
        )
        assert created.status_code == 201, created.text
        # State and the authorization code cannot be replayed.
        assert (
            "auth_error=INVALID_LOGIN"
            in client.get(callback, follow_redirects=False).headers["location"]
        )
        cookie_value = client.cookies.get("merces-session")
        with app.state.accounts.store.connect() as c:
            stored = c.execute("SELECT session_hash FROM auth_sessions").fetchone()[0]
            assert stored == digest(cookie_value) and cookie_value not in stored
        # A new API instance restores the durable session without any provider call.
        with TestClient(create_app(runtime=runtime), base_url=ORIGIN) as restored:
            restored.cookies.set("merces-session", cookie_value)
            assert restored.get("/api/v1/me").json()["id"] == account["id"]
            assert restored.get("/api/v1/me").json()["display_name"] == "Alice"
            assert (
                restored.post("/api/auth/logout", headers=csrf(restored)).status_code
                == 204
            )
        assert client.get("/api/v1/me").status_code == 401


@pytest.mark.parametrize(
    "claims",
    [
        {"iss": "https://wrong.example"},
        {"aud": "other-client"},
        {"exp": 1},
        {"iat": 9999999999},
        {"nonce": "wrong"},
        {"sub": ""},
        {"email_verified": False},
        {"email_verified": "true"},
        {"aud": [CLIENT_ID, "other"], "azp": "other"},
        {"at_hash": "wrong"},
    ],
)
def test_invalid_identity_claims_never_create_session(oidc_api, claims):
    app, provider, _ = oidc_api
    provider.overrides = claims
    with TestClient(app, base_url=ORIGIN) as client:
        response, _ = login(client, provider)
        assert "/#/login?auth_error=" in response.headers["location"]
        assert client.get("/api/auth/session").json()["authenticated"] is False
        assert client.get("/api/v1/me").status_code == 401


@pytest.mark.parametrize(
    "claims,expected",
    [
        ({"name": "  Alice Smith  ", "preferred_username": "alice"}, "Alice Smith"),
        ({"name": " ", "preferred_username": "alice"}, "alice"),
        ({"name": None, "preferred_username": "alice"}, "alice"),
        ({"name": ["invalid"], "preferred_username": 123}, ""),
        ({"name": "A" * 201}, "A" * 200),
    ],
)
def test_provider_name_initializes_account_but_preserves_profile_edits(
    oidc_api, claims, expected
):
    app, provider, _ = oidc_api
    provider.overrides = claims
    with TestClient(app, base_url=ORIGIN) as client:
        login(client, provider)
        account = client.get("/api/v1/me").json()
        assert account["display_name"] == expected
        assert (
            client.patch(
                "/api/v1/me",
                headers=csrf(client),
                json={"display_name": "My chosen name"},
            ).status_code
            == 200
        )
        provider.overrides = {"name": "New provider name"}
        login(client, provider)
        restored = client.get("/api/v1/me").json()
        assert restored["id"] == account["id"]
        assert restored["display_name"] == "My chosen name"


@pytest.mark.parametrize("subject_matches", [True, False])
def test_profile_claims_from_userinfo_require_the_same_subject(
    oidc_api, subject_matches
):
    app, provider, _ = oidc_api
    provider.overrides = {"name": None}
    provider.userinfo = {
        "sub": provider.subject if subject_matches else "someone-else",
        "preferred_username": "alice-work",
    }
    with TestClient(app, base_url=ORIGIN) as client:
        login(client, provider)
        response = client.get("/api/v1/me")
        if subject_matches:
            assert response.status_code == 200
            assert response.json()["display_name"] == "alice-work"
        else:
            assert response.status_code == 401


def test_wrong_browser_state_and_missing_state_fail(oidc_api):
    app, provider, _ = oidc_api
    with (
        TestClient(app, base_url=ORIGIN) as victim,
        TestClient(app, base_url=ORIGIN) as other,
    ):
        start = victim.get("/api/auth/login", follow_redirects=False)
        query = {
            k: v[0]
            for k, v in parse_qs(urlsplit(start.headers["location"]).query).items()
        }
        callback = provider.authorize(query)
        assert (
            "INVALID_LOGIN"
            in other.get(callback, follow_redirects=False).headers["location"]
        )
        # The attack did not consume the legitimate browser's flow.
        assert (
            victim.get(callback, follow_redirects=False)
            .headers["location"]
            .endswith("/#/home")
        )
        assert (
            "INVALID_LOGIN"
            in victim.get("/api/auth/callback?code=x", follow_redirects=False).headers[
                "location"
            ]
        )


def test_csrf_origin_and_raw_tokens_cannot_bypass_session(oidc_api):
    app, provider, _ = oidc_api
    with TestClient(app, base_url=ORIGIN) as client:
        login(client, provider)
        valid = csrf(client)
        for headers in (
            {},
            {"Origin": ORIGIN},
            {**valid, "Origin": "https://attacker.example"},
            {**valid, "X-CSRF-Token": "wrong"},
        ):
            assert (
                client.patch(
                    "/api/v1/me", headers=headers, json={"display_name": "attack"}
                ).status_code
                == 403
            )
        assert (
            client.patch(
                "/api/v1/me", headers=valid, json={"display_name": "Alice"}
            ).status_code
            == 200
        )
        assert (
            client.get(
                "/api/v1/me", headers={"Authorization": "Bearer any-raw-token"}
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/auth/logout", headers={"Origin": "https://attacker.example"}
            ).status_code
            == 403
        )
        assert client.get("/api/v1/me").status_code == 200


def test_two_accounts_email_change_and_key_rotation(oidc_api):
    app, provider, _ = oidc_api
    with TestClient(app, base_url=ORIGIN) as a, TestClient(app, base_url=ORIGIN) as b:
        login(a, provider)
        first = a.get("/api/v1/me").json()["id"]
        customer = a.post(
            "/api/v1/clients", headers=csrf(a), json={"display_name": "Only Alice"}
        ).json()
        provider.rotate()
        provider.subject, provider.email = "opaque/bob", "bob@example.com"
        response, _ = login(b, provider)
        assert response.headers["location"].endswith("/#/home"), response.headers
        second = b.get("/api/v1/me").json()["id"]
        assert first != second
        path = f"/api/v1/clients/{customer['id']}"
        assert b.get(path).status_code == 404
        assert b.delete(path, headers=csrf(b)).status_code == 404
        assert b.get("/api/v1/clients").json()["total"] == 0
        provider.subject, provider.email = "opaque/alice", "new-alice@example.com"
        login(a, provider)
        assert a.get("/api/v1/me").json()["id"] == first
        assert a.get(path).status_code == 200


def test_expiry_and_logout_all_are_immediate(oidc_api):
    app, provider, _ = oidc_api
    with TestClient(app, base_url=ORIGIN) as a, TestClient(app, base_url=ORIGIN) as b:
        login(a, provider)
        login(b, provider)
        assert a.post("/api/auth/logout-all", headers=csrf(a)).status_code == 204
        assert b.get("/api/v1/me").status_code == 401
        login(b, provider)
        with app.state.accounts.store.connect() as c:
            c.execute(
                "UPDATE auth_sessions SET expires_at=?",
                ((datetime.now(UTC) - timedelta(seconds=1)).isoformat(),),
            )
        assert b.get("/api/v1/me").status_code == 401


def test_oidc_runtime_is_explicit_and_production_refuses_dev_identity():
    with pytest.raises(RuntimeError, match="Production requires OIDC"):
        Runtime.environment({"APP_MODE": "production", "AUTH_MODE": "development"})
    with pytest.raises(RuntimeError, match="OIDC authentication requires"):
        Runtime.environment(
            {"APP_MODE": "production", "DATABASE_URL": "postgresql://configured"}
        )


@pytest.mark.parametrize("mode", ["development", "staging", "production"])
def test_hosted_configuration_defaults_to_oidc_and_derived_callback(mode):
    runtime = Runtime.environment(
        {
            "APP_MODE": mode,
            "SUPABASE_URL": "https://example.supabase.co",
            "SUPABASE_SECRET_KEY": "sb_secret_test",
            "OIDC_ISSUER": "https://auth.example.com",
            "OIDC_CLIENT_ID": "test-client",
            "OIDC_CLIENT_SECRET": "test-secret",
            "FRONTEND_URL": "https://example.com/",
        }
    )
    assert runtime.database_backend == "supabase-rest"
    assert runtime.auth_mode == "oidc"
    assert runtime.oidc.redirect_uri == "https://example.com/api/auth/callback"
    assert runtime.oidc.require_verified_email is True
    assert runtime.oidc.session_ttl == 28800


def test_explicit_callback_override_is_still_validated():
    env = {
        "OIDC_ISSUER": "https://auth.example.com",
        "OIDC_CLIENT_ID": "test-client",
        "OIDC_CLIENT_SECRET": "test-secret",
        "FRONTEND_URL": "https://example.com",
        "OIDC_REDIRECT_URI": "https://api.example.com/api/auth/callback",
    }
    assert (
        OidcConfig.environment(env, "production").redirect_uri
        == env["OIDC_REDIRECT_URI"]
    )
    with pytest.raises(RuntimeError, match="must end in"):
        OidcConfig.environment(
            {**env, "OIDC_REDIRECT_URI": "https://api.example.com/wrong"}, "production"
        )


@pytest.mark.parametrize("database_schema", ["merces", "merces_staging"], indirect=True)
def test_oidc_sessions_over_real_postgrest(rest_gateway, database_schema):
    url, key = rest_gateway
    with oidc_provider() as provider:
        config = OidcConfig(
            provider.url,
            CLIENT_ID,
            CLIENT_SECRET,
            ORIGIN + "/api/auth/callback",
            ORIGIN,
            secure=False,
        )
        provider.redirects.add(config.redirect_uri)
        runtime = Runtime(
            "development",
            database_backend="supabase-rest",
            supabase_url="https://test.supabase.co",
            supabase_secret_key=key,
            supabase_schema=database_schema,
            auth_mode="oidc",
            oidc=config,
        )
        app = create_app(runtime=runtime)
        app.state.accounts.store.api.url = url + "/"
        with (
            TestClient(app, base_url=ORIGIN) as a,
            TestClient(app, base_url=ORIGIN) as b,
        ):
            response, _ = login(a, provider)
            assert response.headers["location"].endswith("/#/home"), response.headers
            original = a.get("/api/v1/me").json()["id"]
            assert a.get("/api/v1/me").json()["display_name"] == "Alice"
            customer = a.post(
                "/api/v1/clients",
                headers=csrf(a),
                json={"display_name": "REST Alice only"},
            )
            assert customer.status_code == 201, customer.text
            path = "/api/v1/clients/" + customer.json()["id"]
            assert a.get(path).status_code == 200
            provider.subject, provider.email = "opaque/bob", "bob@example.com"
            login(b, provider)
            assert b.get("/api/v1/me").json()["id"] != original
            assert b.get("/api/v1/me").json()["display_name"] == "Bob"
            assert b.get(path).status_code == 404
            assert b.delete(path, headers=csrf(b)).status_code == 404
            assert a.get(path).status_code == 200
            old_cookie = a.cookies.get("merces-session")
            assert a.post("/api/auth/logout", headers=csrf(a)).status_code == 204
            a.cookies.set("merces-session", old_cookie)
            # The warmed private response cannot bypass durable revocation.
            assert a.get(path).status_code == 401
            assert b.get("/api/v1/me").status_code == 200


@pytest.mark.parametrize("database_schema", ["merces", "merces_staging"], indirect=True)
def test_sql_session_operations_use_the_configured_schema(
    database_url, database_schema
):
    from app.database import PostgresDatabase
    from app.session_store import PostgresSessionStore

    database = PostgresDatabase(database_url)
    account = uuid4()
    with database.connect() as connection:
        assert (
            connection.execute("SELECT current_schema() AS name").fetchone()["name"]
            == database_schema
        )
        connection.execute(
            "INSERT INTO accounts(id,identity_issuer,identity_subject) "
            "VALUES(%s,'test','sql-session')",
            (account,),
        )
    sessions = PostgresSessionStore(database)
    sessions.begin("a" * 64, "b" * 64, "nonce", "verifier")
    assert sessions.consume("a" * 64, "b" * 64) == {
        "nonce": "nonce",
        "code_verifier": "verifier",
    }
    assert sessions.consume("a" * 64, "b" * 64) is None
    sessions.create(
        "c" * 64, account, "csrf", datetime.now(UTC) + timedelta(hours=1), None
    )
    assert sessions.get("c" * 64)["account_id"] == str(account)
    sessions.revoke("c" * 64)
    assert sessions.get("c" * 64) is None


def test_openapi_documents_cookie_auth_and_csrf(oidc_api):
    app, _, _ = oidc_api
    schema = app.openapi()
    assert schema["components"]["securitySchemes"]["CookieSession"]["in"] == "cookie"
    assert "HTTPBearer" not in schema["components"]["securitySchemes"]
    mutation = schema["paths"]["/api/v1/me"]["patch"]
    assert mutation["security"] == [{"CookieSession": []}]
    assert {p["name"] for p in mutation["parameters"]} >= {"Origin", "X-CSRF-Token"}
    assert "403" in mutation["responses"]
    session = schema["paths"]["/api/auth/session"]["get"]
    assert session["security"] == [{"CookieSession": []}, {}]
    assert session["responses"]["200"]["content"]["application/json"]["schema"]["anyOf"]
    login = schema["paths"]["/api/auth/login"]["get"]["responses"]["303"]
    assert {"Location", "Set-Cookie"} == login["headers"].keys()
    logout = schema["paths"]["/api/auth/logout"]["post"]
    assert {p["name"]: p["required"] for p in logout["parameters"]} == {
        "Origin": True,
        "X-CSRF-Token": False,
    }
