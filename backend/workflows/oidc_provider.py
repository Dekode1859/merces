"""Loopback-only OIDC test provider. Never used or deployed by the application."""

import base64
import hashlib
import html
import json
import secrets
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

CLIENT_ID = "merces-oidc-test"
CLIENT_SECRET = "local-oidc-test-only-client-secret"


class TestProvider:
    def __init__(self, *, interactive=False):
        self.interactive = interactive
        self.subject = "opaque/alice"
        self.email = "alice@example.com"
        self.overrides = {}
        self.userinfo = None
        self.header_type = "JWT"
        self.codes = {}
        self.redirects = set()
        self.lock = threading.Lock()
        self.key_number = 0
        self.rotate()

    def rotate(self):
        self.key_number += 1
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        self.jwk.update(kid=f"test-{self.key_number}", use="sig", alg="RS256")

    def authorize(self, query):
        if (
            query.get("client_id") != CLIENT_ID
            or query.get("redirect_uri") not in self.redirects
            or query.get("response_type") != "code"
            or query.get("code_challenge_method") != "S256"
        ):
            raise ValueError("Invalid authorization request")
        code = secrets.token_urlsafe(24)
        with self.lock:
            self.codes[code] = {**query, "subject": self.subject, "email": self.email}
        return (
            query["redirect_uri"]
            + "?"
            + urlencode({"code": code, "state": query["state"]})
        )

    def tokens(self, form):
        with self.lock:
            command = self.codes.pop(form.get("code"), None)
        if command is None or form.get("grant_type") != "authorization_code":
            raise ValueError("Invalid grant")
        verifier = form.get("code_verifier", "")
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        if (
            command["code_challenge"] != challenge
            or form.get("redirect_uri") != command["redirect_uri"]
        ):
            raise ValueError("PKCE or redirect mismatch")
        now = int(time.time())
        claims = {
            "iss": self.url,
            "sub": command["subject"],
            "aud": CLIENT_ID,
            "exp": now + 3600,
            "iat": now,
            "nonce": command["nonce"],
            "email": command["email"],
            "email_verified": True,
            "name": command["subject"].rsplit("/", 1)[-1].title(),
            **self.overrides,
        }
        token = jwt.encode(
            claims,
            self.key,
            algorithm="RS256",
            headers={"kid": self.jwk["kid"], "typ": self.header_type},
        )
        return {
            "access_token": secrets.token_urlsafe(24),
            "id_token": token,
            "token_type": "Bearer",
            "expires_in": 3600,
        }

    def handler(self):
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def reply(self, value, status=200):
                body = json.dumps(value).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def redirect(self, url):
                self.send_response(302)
                self.send_header("Location", url)
                self.end_headers()

            def do_GET(self):
                parsed = urlsplit(self.path)
                query = {
                    key: values[0] for key, values in parse_qs(parsed.query).items()
                }
                if parsed.path == "/.well-known/openid-configuration":
                    return self.reply(
                        {
                            "issuer": provider.url,
                            **(
                                {"userinfo_endpoint": provider.url + "/userinfo"}
                                if provider.userinfo is not None
                                else {}
                            ),
                            "authorization_endpoint": provider.url + "/authorize",
                            "token_endpoint": provider.url + "/token",
                            "jwks_uri": provider.url + "/jwks",
                            "response_types_supported": ["code"],
                            "code_challenge_methods_supported": ["S256"],
                            "token_endpoint_auth_methods_supported": [
                                "client_secret_basic"
                            ],
                            "id_token_signing_alg_values_supported": ["RS256"],
                        }
                    )
                if parsed.path == "/jwks":
                    # Reproduce the hosted gateway rejecting urllib's default UA.
                    if self.headers.get("User-Agent", "").startswith("Python-urllib"):
                        return self.reply({"error": "forbidden"}, 403)
                    return self.reply({"keys": [provider.jwk]})
                if parsed.path == "/userinfo" and provider.userinfo is not None:
                    return self.reply(provider.userinfo)
                if parsed.path == "/authorize" and provider.interactive:
                    fields = "".join(
                        f'<input type="hidden" name="{html.escape(k)}" '
                        f'value="{html.escape(v)}">'
                        for k, v in query.items()
                    )
                    body = (
                        "<!doctype html><title>Test identity provider</title>"
                        "<h1>Test identity provider</h1>"
                        '<form action="/complete" method="get">'
                        + fields
                        + '<label>Test user<select name="test_user">'
                        "<option>alice</option><option>bob</option></select></label>"
                        "<button>Sign in</button></form>"
                    ).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    return self.wfile.write(body)
                if parsed.path in ("/authorize", "/complete"):
                    if parsed.path == "/complete":
                        name = query.pop("test_user", "alice")
                        if name not in ("alice", "bob"):
                            return self.reply({"error": "invalid_request"}, 400)
                        provider.subject, provider.email = (
                            "opaque/" + name,
                            name + "@example.com",
                        )
                    try:
                        return self.redirect(provider.authorize(query))
                    except ValueError:
                        return self.reply({"error": "invalid_request"}, 400)
                return self.reply({"error": "not_found"}, 404)

            def do_POST(self):
                if self.path != "/token":
                    return self.reply({"error": "not_found"}, 404)
                expected = (
                    "Basic "
                    + base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
                )
                if self.headers.get("Authorization") != expected:
                    return self.reply({"error": "invalid_client"}, 401)
                form = {
                    key: value[0]
                    for key, value in parse_qs(
                        self.rfile.read(
                            int(self.headers.get("Content-Length", 0))
                        ).decode()
                    ).items()
                }
                try:
                    return self.reply(provider.tokens(form))
                except ValueError:
                    return self.reply({"error": "invalid_grant"}, 400)

            def log_message(self, *args):
                pass

        return Handler


@contextmanager
def oidc_provider(*, interactive=False):
    provider = TestProvider(interactive=interactive)
    server = ThreadingHTTPServer(("127.0.0.1", 0), provider.handler())
    provider.url = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield provider
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
