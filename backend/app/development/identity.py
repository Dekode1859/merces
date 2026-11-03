"""Local identity issuer. Business endpoints still verify every user JWT."""

from datetime import UTC, datetime, timedelta
from hmac import compare_digest
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import APIRouter, Header, Response

from app.auth import Identity
from app.errors import ApiError

ISSUER = "urn:merces:development"
AUDIENCE = "authenticated"


class DevelopmentIdentityProvider:
    def __init__(self, signing_key: str, subject: str):
        self.key = signing_key
        self.subject = subject

    def issue(self):
        now = datetime.now(UTC)
        expiry = now + timedelta(minutes=5)
        token = jwt.encode(
            {
                "iss": ISSUER,
                "sub": self.subject,
                "aud": AUDIENCE,
                "role": "authenticated",
                "iat": now,
                "exp": expiry,
            },
            self.key,
            algorithm="HS256",
        )
        return {"access_token": token, "expires_at": int(expiry.timestamp())}

    def verify(self, token: str) -> Identity:
        try:
            claims = jwt.decode(
                token,
                self.key,
                algorithms=["HS256"],
                issuer=ISSUER,
                audience=AUDIENCE,
                options={"require": ["exp", "iat", "sub", "iss", "aud", "role"]},
            )
            if claims["role"] != "authenticated":
                raise ValueError("Invalid user role")
            subject = str(UUID(claims["sub"]))
        except (jwt.PyJWTError, ValueError, TypeError) as error:
            raise ApiError(
                401, "UNAUTHENTICATED", "A valid bearer token is required."
            ) from error
        return Identity(issuer=ISSUER, subject=subject)

    def router(self):
        router = APIRouter(include_in_schema=False)

        @router.post("/internal/development/session")
        def session(
            response: Response, authorization: Annotated[str | None, Header()] = None
        ):
            # The Vite server authenticates to this issuer using a server-only
            # service credential. This endpoint accepts no caller-chosen account ID.
            if not authorization or not compare_digest(
                authorization.encode(), f"Bearer {self.key}".encode()
            ):
                raise ApiError(401, "UNAUTHENTICATED", "Authentication is required.")
            response.headers["Cache-Control"] = "no-store"
            return self.issue()

        return router
