"""Durable, single-use OIDC transactions and revocable opaque sessions."""

from datetime import UTC, datetime, timedelta

from psycopg import sql

from app.errors import ApiError


class RpcSessionStore:
    def __init__(self, rpc):
        self.rpc = rpc

    def begin(self, state, browser, nonce, verifier):
        self.rpc(
            "merces_auth_begin",
            p_state=state,
            p_browser=browser,
            p_nonce=nonce,
            p_verifier=verifier,
        )

    def consume(self, state, browser):
        return self.rpc("merces_auth_consume", p_state=state, p_browser=browser)

    def create(self, digest, account, csrf, expires, previous):
        self.rpc(
            "merces_auth_create_session",
            p_hash=digest,
            p_account=str(account),
            p_csrf=csrf,
            p_expires=expires.isoformat(),
            p_previous=previous,
        )

    def get(self, digest):
        return self.rpc("merces_auth_session", p_hash=digest)

    def revoke(self, digest, *, all_sessions=False):
        self.rpc("merces_auth_revoke", p_hash=digest, p_all=all_sessions)


class PostgresSessionStore(RpcSessionStore):
    def __init__(self, database):
        self.database = database
        super().__init__(self.call)

    def call(self, name, **params):
        query = sql.SQL("SELECT public.{}({}) AS result").format(
            sql.Identifier(name), sql.SQL(",").join(sql.Placeholder() for _ in params)
        )
        with self.database.connect() as connection:
            return connection.execute(query, tuple(params.values())).fetchone()[
                "result"
            ]


class SqliteSessionStore:
    """Local/test adapter only, sharing the configured SQLite workspace file."""

    def __init__(self, store):
        self.store = store
        with store.connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS oidc_login_requests (
                    state_hash TEXT PRIMARY KEY, browser_hash TEXT NOT NULL,
                    nonce TEXT NOT NULL, code_verifier TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS auth_sessions (
                    session_hash TEXT PRIMARY KEY, account_id TEXT NOT NULL,
                    csrf_token TEXT NOT NULL, expires_at TEXT NOT NULL, revoked_at TEXT
                );
            """)

    @staticmethod
    def now():
        return datetime.now(UTC).isoformat()

    def begin(self, state, browser, nonce, verifier):
        with self.store.connect() as c:
            c.execute(
                "DELETE FROM oidc_login_requests WHERE expires_at<=?", (self.now(),)
            )
            c.execute(
                "INSERT INTO oidc_login_requests VALUES(?,?,?,?,?)",
                (
                    state,
                    browser,
                    nonce,
                    verifier,
                    (datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
                ),
            )

    def consume(self, state, browser):
        with self.store.connect() as c:
            row = c.execute(
                "DELETE FROM oidc_login_requests WHERE state_hash=? AND "
                "browser_hash=? AND expires_at>? RETURNING nonce,code_verifier",
                (state, browser, self.now()),
            ).fetchone()
            return (
                dict(zip(("nonce", "code_verifier"), row, strict=True)) if row else None
            )

    def create(self, digest, account, csrf, expires, previous):
        with self.store.connect() as c:
            active = c.execute(
                "SELECT 1 FROM documents WHERE kind='account' AND id=? "
                "AND json_extract(data,'$.status')='active'",
                (str(account),),
            ).fetchone()
            if not active:
                raise ApiError(403, "ACCOUNT_DISABLED", "This account is unavailable.")
            c.execute(
                "UPDATE auth_sessions SET revoked_at=? WHERE session_hash=?",
                (self.now(), previous),
            )
            c.execute("DELETE FROM auth_sessions WHERE expires_at<=?", (self.now(),))
            c.execute(
                "INSERT INTO auth_sessions VALUES(?,?,?,?,NULL)",
                (digest, str(account), csrf, expires.isoformat()),
            )

    def get(self, digest):
        with self.store.connect() as c:
            row = c.execute(
                "SELECT s.account_id,s.csrf_token,s.expires_at FROM "
                "auth_sessions s JOIN documents a "
                "ON a.kind='account' AND a.id=s.account_id "
                "WHERE s.session_hash=? AND s.revoked_at IS NULL AND s.expires_at>? "
                "AND json_extract(a.data,'$.status')='active'",
                (digest, self.now()),
            ).fetchone()
            return (
                dict(zip(("account_id", "csrf_token", "expires_at"), row, strict=True))
                if row
                else None
            )

    def revoke(self, digest, *, all_sessions=False):
        with self.store.connect() as c:
            row = c.execute(
                "SELECT account_id FROM auth_sessions WHERE session_hash=? "
                "AND revoked_at IS NULL AND expires_at>?",
                (digest, self.now()),
            ).fetchone()
            c.execute(
                "UPDATE auth_sessions SET revoked_at=? WHERE session_hash=? OR "
                "(? AND account_id=?)",
                (self.now(), digest, all_sessions, row[0] if row else None),
            )
