"""Authorization Code + PKCE at the backend; the browser holds no provider tokens."""

import base64
import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta
from hmac import compare_digest
from typing import Literal
from urllib.parse import urlencode
from uuid import UUID

import httpx
import jwt
from authlib.integrations.base_client.errors import OAuthError
from authlib.integrations.httpx_client import OAuth2Client
from authlib.oauth2.rfc6749.errors import OAuth2Error
from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError
from pydantic import BaseModel

from app.auth import Identity
from app.cache import TTLCache
from app.errors import ApiError, ErrorResponse
from app.oidc_config import OidcConfig, trusted_url


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class SignedIn(BaseModel):
    authenticated: Literal[True]
    account_id: UUID
    csrf_token: str
    expires_at: datetime


class SignedOut(BaseModel):
    authenticated: Literal[False]


class CallbackLogFilter(logging.Filter):
    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) == 5:
            args = list(record.args)
            if str(args[2]).startswith("/api/auth/callback?"):
                args[2] = "/api/auth/callback"
                record.args = tuple(args)
        return True


class OidcService:
    def __init__(self, config: OidcConfig, store, accounts):
        self.config, self.store, self.accounts = config, store, accounts
        self.metadata_cache = TTLCache(ttl=300, capacity=1)
        self.jwks = None
        self.session_cookie = (
            "__Host-merces-session" if config.secure else "merces-session"
        )
        self.login_cookie = "__Host-merces-login" if config.secure else "merces-login"
        logger = logging.getLogger("uvicorn.access")
        if not any(isinstance(f, CallbackLogFilter) for f in logger.filters):
            logger.addFilter(CallbackLogFilter())

    def metadata(self):
        metadata = self.metadata_cache.get("discovery")
        if metadata is not None:
            return metadata
        try:
            with httpx.Client(timeout=10) as client:
                response = client.get(
                    self.config.issuer.rstrip("/") + "/.well-known/openid-configuration"
                )
                response.raise_for_status()
                metadata = response.json()
            if metadata.get("issuer") != self.config.issuer:
                raise ValueError("Issuer mismatch")
            for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
                trusted_url(
                    metadata[name], local=self.config.issuer.startswith("http:")
                )
            if metadata.get("userinfo_endpoint"):
                trusted_url(
                    metadata["userinfo_endpoint"],
                    local=self.config.issuer.startswith("http:"),
                )
            if "S256" not in metadata.get("code_challenge_methods_supported", []):
                raise ValueError("PKCE S256 is required")
            if "code" not in metadata.get("response_types_supported", []):
                raise ValueError("Authorization Code is required")
            methods = metadata.get(
                "token_endpoint_auth_methods_supported", ["client_secret_basic"]
            )
            metadata["client_auth_method"] = next(
                m for m in ("client_secret_basic", "client_secret_post") if m in methods
            )
            # Only tokens obtained directly from the trusted token endpoint reach
            # this client, so a new provider key can be refreshed immediately.
            self.jwks = PyJWKClient(
                metadata["jwks_uri"],
                timeout=10,
                cooldown_duration=0,
                headers={"User-Agent": "merces-oidc/0.1", "Accept": "application/json"},
            )
            self.metadata_cache.put("discovery", metadata)
            return metadata
        except (
            httpx.HTTPError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            RuntimeError,
            StopIteration,
        ):
            raise ApiError(
                503, "AUTH_UNAVAILABLE", "Sign-in is unavailable. Please try again."
            ) from None

    def oauth_client(self, metadata):
        return OAuth2Client(
            self.config.client_id,
            self.config.client_secret,
            token_endpoint_auth_method=metadata["client_auth_method"],
            redirect_uri=self.config.redirect_uri,
            scope="openid profile email",
            code_challenge_method="S256",
            timeout=10,
        )

    def cookie(self, response, name, value, lifetime):
        response.set_cookie(
            name,
            value,
            max_age=lifetime,
            secure=self.config.secure,
            httponly=True,
            samesite="lax",
            path="/",
        )

    def clear_cookie(self, response, name):
        response.delete_cookie(
            name, path="/", secure=self.config.secure, httponly=True, samesite="lax"
        )

    @staticmethod
    def private(response):
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Pragma"] = "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def begin(self):
        metadata = self.metadata()
        browser, state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(4))
        with self.oauth_client(metadata) as client:
            url, state = client.create_authorization_url(
                metadata["authorization_endpoint"],
                state=state,
                nonce=nonce,
                code_verifier=verifier,
            )
        self.store.begin(digest(state), digest(browser), nonce, verifier)
        response = RedirectResponse(url, status_code=303)
        self.cookie(response, self.login_cookie, browser, 600)
        return self.private(response)

    def identity(self, token, nonce, access_token, metadata):
        try:
            key = self.jwks.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                key.key,
                algorithms=["RS256", "ES256"],
                audience=self.config.client_id,
                issuer=self.config.issuer,
                leeway=30,
                options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"]},
            )
            header = jwt.get_unverified_header(token)
            token_type = header.get("typ", "JWT")
            if not isinstance(token_type, str) or token_type.lower() not in (
                "jwt",
                "application/jwt",
            ):
                raise ValueError("ID token required")
            if (
                not isinstance(claims["sub"], str)
                or not claims["sub"]
                or len(claims["sub"]) > 512
                or claims["exp"] <= datetime.now(UTC).timestamp()
            ):
                raise ValueError("Invalid identity")
            if not isinstance(claims["nonce"], str) or not compare_digest(
                claims["nonce"], nonce
            ):
                raise ValueError("Nonce mismatch")
            audience = claims["aud"]
            if (isinstance(audience, list) and len(audience) > 1) or "azp" in claims:
                if claims.get("azp") != self.config.client_id:
                    raise ValueError("Wrong authorized party")
            if "at_hash" in claims:
                hashed = hashlib.sha256(access_token.encode()).digest()
                expected = (
                    base64.urlsafe_b64encode(hashed[: len(hashed) // 2])
                    .rstrip(b"=")
                    .decode()
                )
                if not isinstance(claims["at_hash"], str) or not compare_digest(
                    expected, claims["at_hash"]
                ):
                    raise ValueError("Access token hash mismatch")
            display_name = self.display_name(claims)
            if (
                not claims.get("email")
                or "email_verified" not in claims
                or not display_name
            ) and metadata.get("userinfo_endpoint"):
                with httpx.Client(timeout=10) as client:
                    reply = client.get(
                        metadata["userinfo_endpoint"],
                        headers={"Authorization": f"Bearer {access_token}"},
                    )
                    reply.raise_for_status()
                    user = reply.json()
                if user.get("sub") != claims["sub"]:
                    raise ValueError("Userinfo subject mismatch")
                claims = {
                    **claims,
                    **{k: user[k] for k in ("email", "email_verified") if k in user},
                }
                display_name = display_name or self.display_name(user)
            if self.config.require_verified_email and (
                claims.get("email_verified") is not True or not claims.get("email")
            ):
                raise ApiError(
                    403,
                    "EMAIL_NOT_VERIFIED",
                    "Verify your email with the sign-in provider first.",
                )
            email = (
                validate_email(claims["email"], check_deliverability=False).normalized
                if claims.get("email")
                else None
            )
            return Identity(
                self.config.issuer, claims["sub"], email, display_name
            ), claims["exp"]
        except PyJWKClientConnectionError:
            raise ApiError(
                503, "AUTH_UNAVAILABLE", "Sign-in is unavailable. Please try again."
            ) from None
        except (jwt.PyJWTError, ValueError, TypeError, KeyError, EmailNotValidError):
            raise ApiError(
                401, "INVALID_IDENTITY", "The sign-in response could not be verified."
            ) from None
        except httpx.HTTPError:
            raise ApiError(
                503, "AUTH_UNAVAILABLE", "Sign-in is unavailable. Please try again."
            ) from None

    @staticmethod
    def display_name(claims):
        for key in ("name", "preferred_username"):
            value = claims.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:200]
        return ""

    def callback(self, request):
        query = request.query_params
        state, browser = (
            query.get("state", ""),
            request.cookies.get(self.login_cookie, ""),
        )
        response = None
        try:
            if (
                len(query.getlist("state")) != 1
                or len(state) > 512
                or not state
                or not browser
                or len(browser) > 512
            ):
                raise ApiError(400, "INVALID_LOGIN", "Start sign-in again.")
            flow = self.store.consume(digest(state), digest(browser))
            if flow is None:
                raise ApiError(400, "INVALID_LOGIN", "Start sign-in again.")
            if query.get("error"):
                raise ApiError(401, "SIGN_IN_CANCELLED", "Sign-in was not completed.")
            code = query.get("code", "")
            if len(query.getlist("code")) != 1 or not code or len(code) > 8192:
                raise ApiError(400, "INVALID_LOGIN", "Start sign-in again.")
            metadata = self.metadata()
            try:
                with self.oauth_client(metadata) as client:
                    tokens = client.fetch_token(
                        metadata["token_endpoint"],
                        grant_type="authorization_code",
                        code=code,
                        code_verifier=flow["code_verifier"],
                    )
            except (OAuthError, OAuth2Error, httpx.HTTPError, ValueError, KeyError):
                raise ApiError(
                    401, "SIGN_IN_FAILED", "Sign-in could not be completed."
                ) from None
            if (
                not isinstance(tokens.get("id_token"), str)
                or not isinstance(tokens.get("access_token"), str)
                or str(tokens.get("token_type", "")).lower() != "bearer"
            ):
                raise ApiError(
                    401, "INVALID_IDENTITY", "Sign-in could not be verified."
                )
            identity, identity_expiry = self.identity(
                tokens["id_token"], flow["nonce"], tokens["access_token"], metadata
            )
            account = self.accounts.resolve_account(identity)
            secret, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            expires = min(
                datetime.now(UTC) + timedelta(seconds=self.config.session_ttl),
                datetime.fromtimestamp(identity_expiry, UTC),
            )
            previous = request.cookies.get(self.session_cookie, "")
            self.store.create(
                digest(secret),
                account,
                csrf,
                expires,
                digest(previous) if previous else None,
            )
            response = RedirectResponse(
                self.config.frontend_url + "/#/home", status_code=303
            )
            self.cookie(
                response,
                self.session_cookie,
                secret,
                max(1, int((expires - datetime.now(UTC)).total_seconds())),
            )
        except ApiError as error:
            logging.getLogger(__name__).warning(
                "OIDC callback failed (%s).", error.code
            )
            allowed = {
                "INVALID_LOGIN",
                "SIGN_IN_CANCELLED",
                "SIGN_IN_FAILED",
                "EMAIL_NOT_VERIFIED",
                "INVALID_IDENTITY",
            }
            code = error.code if error.code in allowed else "AUTH_UNAVAILABLE"
            response = RedirectResponse(
                self.config.frontend_url
                + "/#/login?"
                + urlencode({"auth_error": code}),
                status_code=303,
            )
        finally:
            if response is not None:
                self.clear_cookie(response, self.login_cookie)
        return self.private(response)

    def session(self, request):
        if hasattr(request.state, "oidc_session"):
            return request.state.oidc_session
        cookie = request.cookies.get(self.session_cookie, "")
        value = (
            self.store.get(digest(cookie)) if cookie and len(cookie) <= 512 else None
        )
        request.state.oidc_session = value
        return value

    def csrf(self, request, session):
        if request.headers.get("origin") != self.config.frontend_url:
            raise ApiError(403, "FORBIDDEN", "Request origin is not allowed.")
        supplied = request.headers.get("x-csrf-token", "")
        if not supplied or not compare_digest(
            supplied.encode(), session["csrf_token"].encode()
        ):
            raise ApiError(
                403, "INVALID_CSRF", "Reload the workspace before trying again."
            )

    def authenticate(self, request, credentials):
        # ID/access tokens are exchanged only at the callback, never accepted as
        # general API bearer credentials in the session authentication strategy.
        if credentials is not None:
            raise ApiError(401, "UNAUTHENTICATED", "A valid session is required.")
        session = self.session(request)
        if session is None:
            raise ApiError(401, "UNAUTHENTICATED", "A valid session is required.")
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            self.csrf(request, session)
        return UUID(session["account_id"])

    def router(self):
        router = APIRouter(prefix="/api/auth", tags=["authentication"])
        cookie_header = {"schema": {"type": "string"}}
        redirect_headers = {
            "Location": {"schema": {"type": "string", "format": "uri"}},
            "Set-Cookie": cookie_header,
        }

        @router.get(
            "/login",
            response_class=RedirectResponse,
            status_code=303,
            responses={
                303: {
                    "description": "Set the login cookie and redirect to the provider.",
                    "headers": redirect_headers,
                },
                503: {"model": ErrorResponse},
            },
        )
        def login():
            return self.begin()

        @router.get(
            "/callback",
            response_class=RedirectResponse,
            status_code=303,
            responses={
                303: {
                    "description": (
                        "Redirect to the workspace or sign-in page. Clear the login "
                        "cookie and set the session cookie on success."
                    ),
                    "headers": redirect_headers,
                }
            },
            openapi_extra={
                "parameters": [
                    {"name": name, "in": "query", "schema": {"type": "string"}}
                    for name in ("code", "state", "error")
                ]
            },
        )
        def callback(request: Request):
            return self.callback(request)

        @router.get("/session", response_model=SignedIn | SignedOut)
        def session(request: Request):
            value = self.session(request)
            response = JSONResponse(
                {"authenticated": value is not None, **(value or {})}
            )
            if value is None:
                self.clear_cookie(response, self.session_cookie)
            return self.private(response)

        def end_session(request, all_sessions):
            session = self.session(request)
            if session is not None:
                self.csrf(request, session)
                self.store.revoke(
                    digest(request.cookies[self.session_cookie]),
                    all_sessions=all_sessions,
                )
            elif request.headers.get("origin") != self.config.frontend_url:
                raise ApiError(403, "FORBIDDEN", "Request origin is not allowed.")
            response = Response(status_code=204)
            self.clear_cookie(response, self.session_cookie)
            return self.private(response)

        logout_response = {
            204: {
                "description": "Clear the session cookie.",
                "headers": {"Set-Cookie": cookie_header},
            }
        }

        @router.post("/logout", status_code=204, responses=logout_response)
        def logout(request: Request):
            return end_session(request, False)

        @router.post("/logout-all", status_code=204, responses=logout_response)
        def logout_all(request: Request):
            return end_session(request, True)

        return router
