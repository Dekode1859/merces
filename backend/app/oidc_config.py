"""Explicit OIDC deployment settings; only loopback development permits HTTP."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit


def trusted_url(value: str, *, local: bool = False) -> str:
    parsed = urlsplit(value)
    loopback = parsed.hostname in ("localhost", "127.0.0.1", "::1")
    if (
        not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.fragment
        or (
            parsed.scheme != "https"
            and not (local and loopback and parsed.scheme == "http")
        )
    ):
        raise RuntimeError("OIDC URLs require HTTPS, or HTTP loopback in development.")
    return value


@dataclass(frozen=True)
class OidcConfig:
    issuer: str
    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str
    frontend_url: str
    secure: bool = True
    require_verified_email: bool = True
    session_ttl: int = 28800

    @classmethod
    def environment(cls, env: Mapping[str, str], mode: str):
        required = (
            "OIDC_ISSUER",
            "OIDC_CLIENT_ID",
            "OIDC_CLIENT_SECRET",
            "FRONTEND_URL",
        )
        if any(not env.get(name) for name in required):
            raise RuntimeError(
                "OIDC authentication requires " + ", ".join(required) + "."
            )
        local = mode == "development"
        issuer = trusted_url(env["OIDC_ISSUER"], local=local)
        frontend = trusted_url(env["FRONTEND_URL"], local=local).rstrip("/")
        redirect = trusted_url(
            env.get("OIDC_REDIRECT_URI", frontend + "/api/auth/callback"), local=local
        )
        if urlsplit(frontend).path or urlsplit(frontend).query:
            raise RuntimeError(
                "FRONTEND_URL must be an origin without a path or query."
            )
        if urlsplit(issuer).query or urlsplit(redirect).query:
            raise RuntimeError(
                "OIDC issuer and redirect must not have query parameters."
            )
        if urlsplit(redirect).path != "/api/auth/callback":
            raise RuntimeError("OIDC_REDIRECT_URI must end in /api/auth/callback.")
        secure = urlsplit(redirect).scheme == "https"
        if not secure and (
            urlsplit(frontend).netloc != urlsplit(redirect).netloc
            or urlsplit(frontend).scheme != urlsplit(redirect).scheme
        ):
            raise RuntimeError(
                "Local OIDC callback must use the frontend proxy origin."
            )
        verified = env.get("OIDC_REQUIRE_VERIFIED_EMAIL", "true")
        if verified not in ("true", "false"):
            raise RuntimeError("OIDC_REQUIRE_VERIFIED_EMAIL must be true or false.")
        try:
            ttl = int(env.get("SESSION_TTL_SECONDS", "28800"))
        except ValueError as error:
            raise RuntimeError("SESSION_TTL_SECONDS must be an integer.") from error
        if not 300 <= ttl <= 86400:
            raise RuntimeError("SESSION_TTL_SECONDS must be between 300 and 86400.")
        return cls(
            issuer,
            env["OIDC_CLIENT_ID"],
            env["OIDC_CLIENT_SECRET"],
            redirect,
            frontend,
            secure,
            verified == "true",
            ttl,
        )
