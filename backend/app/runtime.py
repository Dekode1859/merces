"""Explicit runtime selection; never infer development from missing services."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID


@dataclass(frozen=True)
class Runtime:
    mode: str
    database_url: str = field(default="", repr=False)
    supabase_url: str = ""
    local_path: Path | None = None
    subject: str = ""
    signing_key: str = field(default="", repr=False)

    @classmethod
    def environment(cls, env: Mapping[str, str]):
        mode = env.get("APP_MODE", "")
        if mode not in ("development", "production"):
            raise RuntimeError(
                "APP_MODE is not set to development or production. Set development "
                "with DEV_DATABASE_PATH, DEV_ACCOUNT_ID and DEV_AUTH_SIGNING_KEY, "
                "or launch production with DATABASE_URL and SUPABASE_URL."
            )
        if mode == "production":
            if any(value for key, value in env.items() if key.startswith("DEV_")):
                raise RuntimeError("Production refuses DEV_* configuration.")
            if not env.get("DATABASE_URL") or not env.get("SUPABASE_URL"):
                raise RuntimeError("Production requires DATABASE_URL and SUPABASE_URL.")
            return cls(mode, env["DATABASE_URL"], env["SUPABASE_URL"])
        if env.get("DATABASE_URL") or env.get("SUPABASE_URL"):
            raise RuntimeError(
                "Development refuses production DATABASE_URL/SUPABASE_URL. "
                "Use DEV_DATABASE_PATH and the local identity configuration."
            )
        required = ("DEV_DATABASE_PATH", "DEV_ACCOUNT_ID", "DEV_AUTH_SIGNING_KEY")
        if any(not env.get(key) for key in required):
            raise RuntimeError("Development requires " + ", ".join(required) + ".")
        path = Path(env["DEV_DATABASE_PATH"])
        if not path.is_absolute() or path.suffix not in (".sqlite", ".sqlite3"):
            raise RuntimeError(
                "DEV_DATABASE_PATH must be an absolute .sqlite/.sqlite3 path."
            )
        try:
            subject = str(UUID(env["DEV_ACCOUNT_ID"]))
        except ValueError as error:
            raise RuntimeError("DEV_ACCOUNT_ID must be a UUID.") from error
        key = env["DEV_AUTH_SIGNING_KEY"]
        if len(key.encode()) < 32:
            raise RuntimeError("DEV_AUTH_SIGNING_KEY must contain at least 32 bytes.")
        return cls(mode, local_path=path, subject=subject, signing_key=key)
