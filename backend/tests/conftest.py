import json
import os
import socket
import subprocess
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app.database import PostgresDatabase
from app.supabase_config import DEFAULT_SCHEMA


def pytest_addoption(parser):
    parser.addoption(
        "--data-backend", choices=("postgresql", "rest"), default="postgresql"
    )
    parser.addoption("--database-schema", default=DEFAULT_SCHEMA)


@pytest.fixture(autouse=True)
def database_schema(request, monkeypatch):
    schema = getattr(request, "param", request.config.getoption("--database-schema"))
    monkeypatch.setenv("SUPABASE_SCHEMA", schema)
    return schema


@pytest.fixture
def rest_gateway(database_url, database_schema):
    """Real PostgREST process against the disposable PostgreSQL database, no mocks."""
    import httpx2

    binary = os.environ.get("TEST_POSTGREST_BINARY")
    if not binary or not Path(binary).is_file():
        pytest.fail("Set TEST_POSTGREST_BINARY to a native PostgREST executable.")
    with psycopg.connect(database_url) as connection:
        role = connection.execute("SELECT current_user").fetchone()[0]
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    signing_key = "postgrest-isolated-test-signing-key-48-bytes-long"
    environment = {
        **os.environ,
        "PGRST_DB_URI": str(database_url),
        "PGRST_DB_SCHEMAS": database_schema,
        "PGRST_DB_ANON_ROLE": "",
        "PGRST_JWT_SECRET": signing_key,
        "PGRST_SERVER_PORT": str(port),
        "PGRST_SERVER_HOST": "127.0.0.1",
        "PGRST_LOG_LEVEL": "crit",
        # Exercise pagination against a smaller cap than the adapter requests.
        "PGRST_DB_MAX_ROWS": "2",
    }
    process = subprocess.Popen(
        [binary], env=environment, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 10
        while True:
            if process.poll() is not None or time.monotonic() > deadline:
                pytest.fail("Local PostgREST did not start.")
            try:
                httpx2.get(url + "/", timeout=1)
                break
            except httpx2.TransportError:
                time.sleep(0.05)
        secret = jwt.encode(
            {"role": role, "exp": datetime.now(UTC) + timedelta(hours=1)},
            signing_key,
            algorithm="HS256",
        )
        yield url, secret
    finally:
        process.terminate()
        process.wait(timeout=10)


@pytest.fixture(scope="session")
def identity_provider():
    """External-provider substitute: real RSA signatures and HTTP JWKS discovery."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update(kid="test-key", use="sig", alg="RS256")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/auth/v1/.well-known/jwks.json":
                self.send_error(404)
                return
            body = json.dumps({"keys": [jwk]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"

    def token(subject=None, **claims):
        now = datetime.now(UTC)
        payload = {
            "iss": f"{url}/auth/v1",
            "sub": str(subject or uuid4()),
            "aud": "authenticated",
            "role": "authenticated",
            "iat": now,
            "exp": now + timedelta(minutes=5),
        }
        payload.update(claims)
        return jwt.encode(payload, key, algorithm="RS256", headers={"kid": "test-key"})

    yield url, token
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.fixture
def database_url(request, database_schema):
    admin_url = os.environ.get("TEST_DATABASE_URL")
    if not admin_url:
        pytest.skip(
            "SQL integration is opt-in: set TEST_DATABASE_URL to a local test database."
        )
    name = f"merces_test_{uuid4().hex}"
    with psycopg.connect(admin_url, autocommit=True, connect_timeout=5) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))

    class RedactedDsn(str):
        def __repr__(self):
            return "'<test database connection>'"

    url = RedactedDsn(make_conninfo(admin_url, dbname=name, connect_timeout=5))
    try:
        if getattr(request, "param", "migrated") != "empty":
            from app.migrate import migrate

            migrate(url, database_schema)
        yield url
    finally:
        # Only the uniquely named database created by this fixture is removed.
        with psycopg.connect(
            admin_url, autocommit=True, connect_timeout=5
        ) as connection:
            # PostgREST has exited, but its PostgreSQL sessions (or an autovacuum
            # worker) can briefly remain. A CREATEDB test role cannot terminate a
            # superuser maintenance worker. Allow normal cleanup before FORCE.
            deadline = time.monotonic() + 5
            while (
                connection.execute(
                    "SELECT 1 FROM pg_stat_activity WHERE datname = %s LIMIT 1", (name,)
                ).fetchone()
                and time.monotonic() < deadline
            ):
                time.sleep(0.05)
            connection.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
            )


@pytest.fixture
def profile_api(database_url, identity_provider, request, database_schema):
    from app.main import create_app

    url, token = identity_provider
    if request.config.getoption("--data-backend") == "rest":
        from app.auth import SupabaseIdentityVerifier
        from app.runtime import Runtime

        gateway, key = request.getfixturevalue("rest_gateway")
        app = create_app(
            runtime=Runtime(
                "production",
                supabase_url=gateway,
                database_backend="supabase-rest",
                supabase_secret_key=key,
                supabase_schema=database_schema,
            )
        )
        # Native PostgREST has no Supabase /rest/v1 gateway prefix.
        app.state.accounts.store.api.url = gateway + "/"
        app.state.identity_verifier = SupabaseIdentityVerifier(url)
    else:
        app = create_app(database_url=database_url, supabase_url=url)
    return app, token


@pytest.fixture
def fail_invoice_storage(database_url, database_schema):
    @contextmanager
    def inject_failure():
        with PostgresDatabase(database_url, database_schema).connect() as connection:
            connection.execute("""
                CREATE FUNCTION test_storage_failure() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                    RAISE EXCEPTION 'Injected transient persistence failure'
                        USING ERRCODE = '40001';
                END $$;
                CREATE TRIGGER test_storage_failure BEFORE INSERT ON invoices
                FOR EACH ROW EXECUTE FUNCTION test_storage_failure();
            """)
        try:
            yield
        finally:
            with PostgresDatabase(
                database_url, database_schema
            ).connect() as connection:
                connection.execute(
                    "DROP TRIGGER test_storage_failure ON invoices; "
                    "DROP FUNCTION test_storage_failure();"
                )

    return inject_failure


@pytest.fixture
def rest_store(request, database_schema):
    if request.config.getoption("--data-backend") != "rest":
        pytest.skip("Requires --data-backend rest and TEST_POSTGREST_BINARY.")
    url, key = request.getfixturevalue("rest_gateway")
    from app.supabase_rest import RestStore

    store = RestStore(url, key, database_schema)
    store.api.url = url + "/"
    yield store
    store.api.close()
