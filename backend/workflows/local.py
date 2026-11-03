"""Disposable local HTTP environment; production auth and persistence still run."""

import json
import os
import socket
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

import jwt
import psycopg
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app.main import create_app
from app.migrate import migrate


@contextmanager
def local_api():
    admin_url = os.environ.get("TEST_DATABASE_URL")
    if not admin_url:
        raise RuntimeError("Set TEST_DATABASE_URL to a local CREATEDB test role.")
    database_name = f"merces_workflow_{uuid4().hex}"
    with psycopg.connect(admin_url, autocommit=True, connect_timeout=5) as connection:
        connection.execute(
            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name))
        )
    try:
        database_url = make_conninfo(admin_url, dbname=database_name, connect_timeout=5)
        migrate(database_url)
        with identity_server() as (identity_url, tokens):
            application = create_app(
                database_url=database_url, supabase_url=identity_url
            )
            with running_server(application) as base_url:
                yield base_url, tokens
    finally:
        # This name is generated above; no caller-supplied database is ever dropped.
        with psycopg.connect(
            admin_url, autocommit=True, connect_timeout=5
        ) as connection:
            connection.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(
                    sql.Identifier(database_name)
                )
            )


@contextmanager
def identity_server():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update(kid="workflow-key", use="sig", alg="RS256")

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

    def token():
        now = datetime.now(UTC)
        return jwt.encode(
            {
                "iss": f"{url}/auth/v1",
                "sub": str(uuid4()),
                "aud": "authenticated",
                "role": "authenticated",
                "iat": now,
                "exp": now + timedelta(hours=1),
            },
            key,
            algorithm="RS256",
            headers={"kid": "workflow-key"},
        )

    try:
        yield url, token
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@contextmanager
def running_server(application):
    server = uvicorn.Server(uvicorn.Config(application, log_level="warning"))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [listener]}, daemon=True
        )
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started and thread.is_alive():
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.01)
            if not server.started:
                raise RuntimeError("Local HTTP API failed to start.")
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            if thread.is_alive():
                raise RuntimeError("Local HTTP API failed to stop.")


@contextmanager
def local_file_api():
    """Explicit test environment with SQLite storage and signed local identities."""
    import secrets
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from app.development.identity import DevelopmentIdentityProvider
    from app.runtime import Runtime

    with TemporaryDirectory(prefix="merces_local_workflow_") as directory:
        runtime = Runtime.environment(
            {
                "APP_MODE": "development",
                "DEV_DATABASE_PATH": str(Path(directory) / "workspace.sqlite3"),
                "DEV_ACCOUNT_ID": str(uuid4()),
                "DEV_AUTH_SIGNING_KEY": secrets.token_urlsafe(48),
            }
        )

        def token():
            return DevelopmentIdentityProvider(
                runtime.signing_key, str(uuid4())
            ).issue()["access_token"]

        with running_server(create_app(runtime=runtime)) as url:
            yield url, token
