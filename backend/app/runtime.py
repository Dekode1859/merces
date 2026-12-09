"""Explicit runtime selection; never infer development from missing services."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from app.oidc_config import OidcConfig
from app.supabase_config import DEFAULT_SCHEMA, configured_schema, validate_secret


@dataclass(frozen=True)
class Runtime:
    mode: str
    database_url: str = field(default="", repr=False)
    supabase_url: str = ""
    local_path: Path | None = None
    subject: str = ""
    signing_key: str = field(default="", repr=False)
    database_backend: str = ""
    supabase_secret_key: str = field(default="", repr=False)
    auth_mode: str = ""
    oidc: OidcConfig | None = None
    supabase_schema: str = DEFAULT_SCHEMA

    @classmethod
    def environment(cls, env: Mapping[str, str]):
        schema = configured_schema(env)
        mode = env.get("APP_MODE", "")
        if mode not in ("local", "development", "staging", "production"):
            raise RuntimeError(
                "APP_MODE must be local, development, staging or production. "
                "Set development with DEV_DATABASE_PATH, DEV_ACCOUNT_ID and "
                "DEV_AUTH_SIGNING_KEY, "
                "or launch production with DATABASE_URL and SUPABASE_URL."
            )
        if mode == "local":
            if (
                env.get("AUTH_MODE", "local") != "local"
                or env.get("DATABASE_BACKEND", "sqlite") != "sqlite"
            ):
                raise RuntimeError("Local mode requires local identity and SQLite.")
            if any(
                env.get(key)
                for key in ("DATABASE_URL", "SUPABASE_URL", "SUPABASE_SECRET_KEY")
            ) or any(value for key, value in env.items() if key.startswith("DEV_")):
                raise RuntimeError(
                    "Local mode refuses hosted database and DEV_* settings."
                )
            path = Path(
                env.get("LOCAL_DATABASE_PATH")
                or Path(__file__).resolve().parents[2] / ".local" / "merces.sqlite3"
            )
            if not path.is_absolute() or path.suffix not in (".sqlite", ".sqlite3"):
                raise RuntimeError(
                    "LOCAL_DATABASE_PATH must be an absolute .sqlite/.sqlite3 path."
                )
            return cls(
                mode, local_path=path, database_backend="sqlite", auth_mode="local"
            )
        deployed = mode in ("staging", "production")
        auth_mode = env.get(
            "AUTH_MODE",
            "development"
            if mode == "development" and env.get("DEV_ACCOUNT_ID")
            else "oidc",
        )
        if auth_mode not in ("development", "oidc"):
            raise RuntimeError("AUTH_MODE must be development or oidc.")
        if deployed and auth_mode != "oidc":
            raise RuntimeError(f"{mode.capitalize()} requires OIDC authentication.")
        if deployed and any(
            value for name, value in env.items() if name.startswith("DEV_")
        ):
            raise RuntimeError(f"{mode.capitalize()} refuses DEV_* configuration.")
        backend = env.get(
            "DATABASE_BACKEND",
            "supabase-rest"
            if env.get("SUPABASE_URL")
            else "sqlite"
            if mode == "development"
            else "postgresql",
        )
        if backend not in ("sqlite", "postgresql", "supabase-rest"):
            raise RuntimeError("Unknown DATABASE_BACKEND.")
        if backend == "supabase-rest":
            url = env.get("SUPABASE_URL", "").rstrip("/")
            key = env.get("SUPABASE_SECRET_KEY", "")
            parsed = urlsplit(url)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.path
                or parsed.query
                or parsed.fragment
                or parsed.username
            ):
                raise RuntimeError("SUPABASE_URL must be an HTTPS project origin.")
            validate_secret(key)
            if deployed or auth_mode == "oidc":
                if any(value for name, value in env.items() if name.startswith("DEV_")):
                    raise RuntimeError("Production refuses DEV_* configuration.")
                return cls(
                    mode,
                    supabase_url=url,
                    database_backend=backend,
                    supabase_secret_key=key,
                    supabase_schema=schema,
                    auth_mode="oidc",
                    oidc=OidcConfig.environment(env, mode),
                )
            if env.get("DEV_DATABASE_PATH"):
                raise RuntimeError(
                    "Supabase REST development refuses DEV_DATABASE_PATH."
                )
            subject, signing_key = cls.development_identity(env)
            return cls(
                mode,
                supabase_url=url,
                subject=subject,
                signing_key=signing_key,
                database_backend=backend,
                supabase_secret_key=key,
                supabase_schema=schema,
                auth_mode="development",
            )
        if deployed:
            if backend != "postgresql":
                raise RuntimeError(
                    f"{mode.capitalize()} requires PostgreSQL or Supabase REST."
                )
            if not env.get("DATABASE_URL"):
                raise RuntimeError(f"{mode.capitalize()} requires DATABASE_URL.")
            database = urlsplit(env["DATABASE_URL"])
            if (
                database.scheme not in ("postgres", "postgresql")
                or not database.hostname
            ):
                raise RuntimeError("DATABASE_URL must be a PostgreSQL server URL.")
            return cls(
                mode,
                env["DATABASE_URL"],
                supabase_schema=schema,
                auth_mode="oidc",
                oidc=OidcConfig.environment(env, mode),
            )
        if backend != "sqlite":
            raise RuntimeError("Development requires SQLite or Supabase REST.")
        if (
            env.get("DATABASE_URL")
            or env.get("SUPABASE_URL")
            or env.get("SUPABASE_SECRET_KEY")
        ):
            raise RuntimeError(
                "Development refuses production DATABASE_URL/SUPABASE_URL. "
                "Use DEV_DATABASE_PATH and the local identity configuration."
            )
        if auth_mode == "oidc":
            if any(
                value
                for name, value in env.items()
                if name.startswith("DEV_") and name != "DEV_DATABASE_PATH"
            ):
                raise RuntimeError("OIDC refuses development identity configuration.")
            path = Path(env.get("DEV_DATABASE_PATH", ""))
            if not path.is_absolute() or path.suffix not in (".sqlite", ".sqlite3"):
                raise RuntimeError("Local OIDC requires an absolute DEV_DATABASE_PATH.")
            return cls(
                mode,
                local_path=path,
                supabase_schema=schema,
                auth_mode="oidc",
                oidc=OidcConfig.environment(env, mode),
            )
        required = ("DEV_DATABASE_PATH", "DEV_ACCOUNT_ID", "DEV_AUTH_SIGNING_KEY")
        if any(not env.get(key) for key in required):
            raise RuntimeError("Development requires " + ", ".join(required) + ".")
        path = Path(env["DEV_DATABASE_PATH"])
        if not path.is_absolute() or path.suffix not in (".sqlite", ".sqlite3"):
            raise RuntimeError(
                "DEV_DATABASE_PATH must be an absolute .sqlite/.sqlite3 path."
            )
        subject, key = cls.development_identity(env)
        return cls(
            mode,
            local_path=path,
            supabase_schema=schema,
            subject=subject,
            signing_key=key,
            auth_mode="development",
        )

    @staticmethod
    def development_identity(env):
        if not env.get("DEV_ACCOUNT_ID") or not env.get("DEV_AUTH_SIGNING_KEY"):
            raise RuntimeError(
                "Development requires DEV_ACCOUNT_ID and DEV_AUTH_SIGNING_KEY."
            )
        try:
            subject = str(UUID(env["DEV_ACCOUNT_ID"]))
        except ValueError as error:
            raise RuntimeError("DEV_ACCOUNT_ID must be a UUID.") from error
        key = env["DEV_AUTH_SIGNING_KEY"]
        if len(key.encode()) < 32:
            raise RuntimeError("DEV_AUTH_SIGNING_KEY must contain at least 32 bytes.")
        return subject, key
