import json
import os
import threading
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
def database_url(request):
    admin_url = os.environ.get("TEST_DATABASE_URL")
    if not admin_url:
        pytest.fail("Set TEST_DATABASE_URL to a local PostgreSQL admin connection.")
    name = f"invoice_test_{uuid4().hex}"
    with psycopg.connect(admin_url, autocommit=True, connect_timeout=5) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))

    class RedactedDsn(str):
        def __repr__(self):
            return "'<test database connection>'"

    url = RedactedDsn(make_conninfo(admin_url, dbname=name, connect_timeout=5))
    try:
        if getattr(request, "param", "migrated") != "empty":
            with psycopg.connect(url) as connection:
                for migration in sorted(Path("supabase/migrations").glob("*.sql")):
                    connection.execute(migration.read_text())
        yield url
    finally:
        # Only the uniquely named database created by this fixture is removed.
        with psycopg.connect(
            admin_url, autocommit=True, connect_timeout=5
        ) as connection:
            connection.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
            )


@pytest.fixture
def profile_api(database_url, identity_provider):
    from app.main import create_app

    url, token = identity_provider
    app = create_app(database_url=database_url, supabase_url=url)
    return app, token


@pytest.fixture
def fail_invoice_storage(database_url):
    @contextmanager
    def inject_failure():
        with psycopg.connect(database_url) as connection:
            connection.execute("""
                CREATE FUNCTION invoicing.test_storage_failure() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                    RAISE EXCEPTION 'Injected transient persistence failure'
                        USING ERRCODE = '40001';
                END $$;
                CREATE TRIGGER test_storage_failure BEFORE INSERT ON invoicing.invoices
                FOR EACH ROW EXECUTE FUNCTION invoicing.test_storage_failure();
            """)
        try:
            yield
        finally:
            with psycopg.connect(database_url) as connection:
                connection.execute(
                    "DROP TRIGGER test_storage_failure ON invoicing.invoices; "
                    "DROP FUNCTION invoicing.test_storage_failure();"
                )

    return inject_failure
