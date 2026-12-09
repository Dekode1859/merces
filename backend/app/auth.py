from dataclasses import dataclass
from typing import Annotated, Protocol
from uuid import UUID

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError

from app.errors import ApiError


@dataclass(frozen=True)
class Identity:
    issuer: str
    subject: str
    email: str | None = None
    display_name: str = ""


class IdentityVerifier(Protocol):
    def verify(self, token: str) -> Identity: ...


class SupabaseIdentityVerifier:
    def __init__(self, url: str):
        self.issuer = f"{url.rstrip('/')}/auth/v1" if url else ""
        self.keys = (
            PyJWKClient(f"{self.issuer}/.well-known/jwks.json", timeout=5)
            if self.issuer
            else None
        )

    def verify(self, token: str) -> Identity:
        if self.keys is None:
            raise ApiError(503, "AUTH_UNAVAILABLE", "Authentication is not configured.")
        try:
            key = self.keys.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                key.key,
                algorithms=["RS256", "ES256"],
                issuer=self.issuer,
                audience="authenticated",
                options={"require": ["exp", "iat", "sub", "iss", "aud"]},
            )
            subject = str(UUID(claims["sub"]))
            if claims.get("role") != "authenticated":
                raise ValueError("Not a user access token")
        except PyJWKClientConnectionError as error:
            raise ApiError(
                503, "AUTH_UNAVAILABLE", "Identity provider is unavailable."
            ) from error
        except (jwt.PyJWTError, ValueError, TypeError) as error:
            raise ApiError(
                401, "UNAUTHENTICATED", "A valid bearer token is required."
            ) from error
        return Identity(issuer=self.issuer, subject=subject, email=claims.get("email"))


bearer = HTTPBearer(auto_error=False)


def current_account(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> UUID:
    if hasattr(request.state, "account"):
        return request.state.account
    if getattr(request.app.state, "configuration_error", None):
        raise ApiError(
            503, "CONFIGURATION_REQUIRED", request.app.state.configuration_error
        )
    if local_account := getattr(request.app.state, "local_account", None):
        request.state.account = local_account
        return local_account
    session_auth = getattr(request.app.state, "session_auth", None)
    if session_auth is not None:
        account = session_auth.authenticate(request, credentials)
        request.state.account = account
        return account
    if credentials is None:
        raise ApiError(401, "UNAUTHENTICATED", "A valid bearer token is required.")
    verifier: IdentityVerifier = request.app.state.identity_verifier
    identity = verifier.verify(credentials.credentials)
    account = request.app.state.accounts.resolve_account(identity)
    request.state.account = account
    return account
