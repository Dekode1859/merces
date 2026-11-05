"""One application schema for REST, direct PostgreSQL, and initialization."""

import os
import re
from collections.abc import Mapping

import jwt

DEFAULT_SCHEMA = "merces"


def configured_schema(env: Mapping[str, str] | None = None) -> str:
    values = os.environ if env is None else env
    return schema_name(values.get("SUPABASE_SCHEMA", DEFAULT_SCHEMA))


def schema_name(value: str) -> str:
    if (
        not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", value)
        or value.startswith("pg_")
        or value
        in {"public", "auth", "storage", "extensions", "information_schema", "realtime"}
    ):
        raise RuntimeError(
            "SUPABASE_SCHEMA must be a lowercase application schema name."
        )
    return value


def validate_secret(key: str) -> None:
    if key.startswith("sb_secret_"):
        return
    try:
        # Configuration check only; PostgREST verifies the signature and expiry.
        claims = jwt.decode(key, options={"verify_signature": False})
        if claims.get("role") == "service_role":
            return
    except jwt.PyJWTError:
        pass
    raise RuntimeError(
        "SUPABASE_SECRET_KEY must be a server-only secret key or service_role JWT."
    )
