"""Development-only persistence using SQLite transactions and account-scoped records."""

import json
import sqlite3
from contextlib import closing, contextmanager
from uuid import uuid4

from app.record_transaction import RecordTransaction, now
from app.workspace.schemas import SettingsPatch


def encode(value):
    return json.dumps(value, default=str)


class LocalStore:
    def __init__(self, path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS documents (
                    kind TEXT NOT NULL, id TEXT NOT NULL, account_id TEXT NOT NULL,
                    data TEXT NOT NULL, PRIMARY KEY(kind, id)
                );
                CREATE INDEX IF NOT EXISTS document_owner
                    ON documents(kind, account_id);
                CREATE TABLE IF NOT EXISTS identities (
                    issuer TEXT NOT NULL, subject TEXT NOT NULL,
                    account_id TEXT NOT NULL,
                    PRIMARY KEY(issuer, subject)
                );
            """)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=15)) as connection:
            with connection:
                yield connection

    @contextmanager
    def transaction(self):
        with self.connect() as connection:
            # All changes in a service operation, including number allocation and
            # idempotency results, commit together. Exceptions roll everything back.
            connection.execute("BEGIN IMMEDIATE")
            yield LocalTransaction(connection)

    def resolve_account(self, identity):
        with self.transaction() as tx:
            row = tx.connection.execute(
                "SELECT account_id FROM identities WHERE issuer=? AND subject=?",
                (identity.issuer, identity.subject),
            ).fetchone()
            account = row[0] if row else str(uuid4())
            if not row:
                tx.connection.execute(
                    "INSERT INTO identities VALUES (?, ?, ?)",
                    (identity.issuer, identity.subject, account),
                )
                stamp = now()
                settings_id = str(uuid4())
                tx.put(
                    "account",
                    account,
                    {
                        "id": account,
                        "display_name": "",
                        "email": identity.email,
                        "settings_profile_id": settings_id,
                        "status": "active",
                        "created_at": stamp,
                        "updated_at": stamp,
                    },
                )
                tx.put(
                    "settings",
                    account,
                    {
                        **SettingsPatch().model_dump(mode="json"),
                        "id": settings_id,
                        "account_id": account,
                        "created_at": stamp,
                        "updated_at": stamp,
                    },
                )
            return account


class LocalTransaction(RecordTransaction):
    def __init__(self, connection):
        self.connection = connection

    def get(self, kind, account, identifier=None):
        query = "SELECT data FROM documents WHERE kind=? AND account_id=?"
        values = [kind, str(account)]
        if identifier is not None:
            query += " AND id=?"
            values.append(str(identifier))
        row = self.connection.execute(query, values).fetchone()
        return json.loads(row[0]) if row else None

    def records(self, kind, account):
        return [
            json.loads(row[0])
            for row in self.connection.execute(
                "SELECT data FROM documents WHERE kind=? AND account_id=?",
                (kind, str(account)),
            ).fetchall()
        ]

    def put(self, kind, account, value):
        self.connection.execute(
            "INSERT INTO documents VALUES (?, ?, ?, ?) "
            "ON CONFLICT(kind,id) DO UPDATE SET data=excluded.data "
            "WHERE documents.account_id=excluded.account_id",
            (kind, str(value["id"]), str(account), encode(value)),
        )

    def delete(self, kind, account, identifier):
        self.connection.execute(
            "DELETE FROM documents WHERE kind=? AND account_id=? AND id=?",
            (kind, str(account), str(identifier)),
        )

    def next_number(self, issuer_id, financial_year):
        # Derive ownership from the issuer record inside this same transaction.
        row = self.connection.execute(
            "SELECT account_id FROM documents WHERE kind='issuer' AND id=?",
            (str(issuer_id),),
        ).fetchone()
        account = row[0]
        identifier = f"{issuer_id}:{financial_year}"
        sequence = self.get("sequence", account, identifier)
        number = sequence["number"] + 1 if sequence else 1
        self.put("sequence", account, {"id": identifier, "number": number})
        return number
