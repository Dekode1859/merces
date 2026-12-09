import os
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.openapi.utils import get_openapi
from starlette.exceptions import HTTPException
from starlette.routing import Match

from app.assets import AssetRepository, asset_router
from app.auth import Identity, SupabaseIdentityVerifier, bearer, current_account
from app.cache import TTLCache
from app.database import PostgresDatabase
from app.errors import (
    ApiError,
    ErrorResponse,
    api_error_handler,
    http_error_handler,
    validation_error_handler,
)
from app.invoices.repository import InvoiceRepository
from app.invoices.routes import invoice_router
from app.invoices.service import InvoiceService
from app.profiles.repository import PostgresProfiles, Profiles
from app.profiles.schemas import IssuerInput, IssuerPatch, IssuerProfile
from app.runtime import Runtime
from app.supabase_config import configured_schema
from app.workspace.repository import WorkspaceRepository
from app.workspace.routes import workspace_router


def create_app(
    *,
    database_url: str | None = None,
    supabase_url: str | None = None,
    runtime: Runtime | None = None,
    allow_container_peers: bool = False,
) -> FastAPI:
    configuration_error = None
    if runtime is None:
        if database_url is not None or supabase_url is not None:
            # Explicit dependency construction is used by contract/integration tests.
            runtime = Runtime(
                "production",
                database_url or "",
                supabase_url or "",
                supabase_schema=configured_schema(),
            )
        else:
            try:
                runtime = Runtime.environment(os.environ)
            except RuntimeError as error:
                configuration_error = str(error)
                runtime = Runtime("unconfigured")

    rest_store = None

    @asynccontextmanager
    async def lifespan(application):
        if configuration_error:
            raise RuntimeError(configuration_error)
        if runtime.mode == "local":
            application.state.local_account = await run_in_threadpool(
                accounts.resolve_account,
                Identity(issuer="merces:local", subject="owner"),
            )
        if rest_store:
            rest_store.api.open()
        try:
            yield
        finally:
            if rest_store:
                rest_store.api.close()

    application = FastAPI(title="merces API", version="0.1.0", lifespan=lifespan)
    application.state.configuration_error = configuration_error
    application.add_exception_handler(ApiError, api_error_handler)
    application.add_exception_handler(RequestValidationError, validation_error_handler)
    application.add_exception_handler(HTTPException, http_error_handler)
    if (
        runtime.mode in ("local", "development")
        or runtime.database_backend == "supabase-rest"
    ):
        from app.record_repositories import (
            RecordAssets,
            RecordProfiles,
            RecordWorkspace,
        )

        if runtime.database_backend == "supabase-rest":
            from app.supabase_rest import RestStore

            if not runtime.supabase_url or not runtime.supabase_secret_key:
                raise RuntimeError("Supabase REST requires project URL and secret key.")
            store = RestStore(
                runtime.supabase_url,
                runtime.supabase_secret_key,
                runtime.supabase_schema,
            )
            rest_store = store
        else:
            from app.development.storage import LocalStore

            if not runtime.local_path:
                raise RuntimeError("SQLite requires explicit storage configuration.")
            store = LocalStore(runtime.local_path)
        profiles: Profiles = RecordProfiles(store)
        accounts = RecordWorkspace(store)
        assets = RecordAssets(store)
        invoices = store
    else:
        database = PostgresDatabase(runtime.database_url, runtime.supabase_schema)
        profiles = PostgresProfiles(database)
        accounts = WorkspaceRepository(database)
        assets = AssetRepository(database)
        invoices = InvoiceRepository(database)

    session_auth = None
    if runtime.mode == "local":
        verifier = None
    elif runtime.auth_mode == "oidc":
        from app.oidc import OidcService
        from app.session_store import (
            PostgresSessionStore,
            RpcSessionStore,
            SqliteSessionStore,
        )

        if runtime.oidc is None:
            raise RuntimeError("OIDC configuration is required.")
        if rest_store:
            sessions = RpcSessionStore(rest_store.api.rpc)
        elif runtime.local_path:
            sessions = SqliteSessionStore(store)
        else:
            sessions = PostgresSessionStore(database)
        session_auth = OidcService(runtime.oidc, sessions, accounts)
        application.include_router(session_auth.router())
        verifier = None
    elif runtime.mode == "development":
        from app.development.identity import DevelopmentIdentityProvider

        if not runtime.subject or not runtime.signing_key:
            raise RuntimeError(
                "Development requires explicit storage and identity configuration."
            )
        verifier = DevelopmentIdentityProvider(runtime.signing_key, runtime.subject)
        application.include_router(verifier.router())
    else:
        if runtime.local_path or runtime.subject or runtime.signing_key:
            raise RuntimeError(
                "Production refuses development storage and identity configuration."
            )
        verifier = SupabaseIdentityVerifier(runtime.supabase_url)
    application.state.accounts = accounts
    application.state.session_auth = session_auth
    application.state.identity_verifier = verifier
    application.include_router(asset_router(assets))
    application.include_router(workspace_router(accounts))
    application.include_router(invoice_router(InvoiceService(invoices)))
    responses = TTLCache()

    @application.middleware("http")
    async def private_data(request: Request, call_next):
        if not request.url.path.startswith("/api/v1/"):
            return await call_next(request)
        if not any(
            route.matches(request.scope)[0] == Match.FULL
            for route in application.routes
        ):
            response = await call_next(request)
            response.headers["Cache-Control"] = "private, no-store"
            return response
        try:
            credentials = await bearer(request)
            account = await run_in_threadpool(current_account, request, credentials)
            cacheable = (
                rest_store is not None
                and request.method == "GET"
                and not request.url.path.startswith("/api/v1/assets/")
                and not request.url.path.endswith(("/pdf", "/finalization"))
            )
            key = None
            if cacheable:
                # One cheap revision read replaces the full repository read on a
                # hit. Another worker's committed writes invalidate these keys too.
                revision = await run_in_threadpool(rest_store.revision, account)
                key = (account, revision, request.url.path, request.url.query)
                cached = responses.get(key)
                if cached is not None:
                    body, headers = cached
                    return Response(body, headers=headers)
            response = await call_next(request)
            response.headers["Cache-Control"] = "private, no-store"
            if (
                key is not None
                and response.status_code == 200
                and "application/json" in response.headers.get("content-type", "")
                and "set-cookie" not in response.headers
            ):
                body = b"".join([chunk async for chunk in response.body_iterator])
                headers = dict(response.headers)
                if len(body) <= 1024 * 1024:
                    responses.put(key, (body, headers))
                return Response(body, headers=headers)
            return response
        except ApiError as error:
            response = await api_error_handler(request, error)
            response.headers["Cache-Control"] = "private, no-store"
            return response

    origins = [
        origin.strip()
        for origin in os.getenv("ALLOWED_ORIGINS", "").split(",")
        if origin.strip()
    ]
    if runtime.auth_mode == "oidc":
        origins = [runtime.oidc.frontend_url]
    if runtime.mode == "local":

        @application.middleware("http")
        async def local_requests(request: Request, call_next):
            origin = request.headers.get("origin")
            local_peer = request.client is not None and request.client.host in (
                "127.0.0.1",
                "::1",
            )
            cross_origin = request.url.path.startswith("/api/") and (
                request.headers.get("sec-fetch-site") in ("cross-site", "same-site")
                or (
                    origin is not None and origin != f"http://{request.headers['host']}"
                )
            )
            # Compose publishes the container's bridge listener on host loopback.
            if (not allow_container_peers and not local_peer) or cross_origin:
                return await api_error_handler(
                    request, ApiError(403, "FORBIDDEN", "Local access is required.")
                )
            return await call_next(request)

        application.add_middleware(
            TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"]
        )
    elif origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=runtime.auth_mode == "oidc",
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "Idempotency-Key",
                "X-CSRF-Token",
            ],
        )

    @application.get("/api/health", tags=["health"])
    def health() -> dict[str, str]:
        """Process liveness only; does not check database or authentication."""
        return {"status": "ok"}

    @application.get(
        "/api/v1/issuer-profile",
        tags=["issuer-profile"],
        response_model=IssuerProfile,
        responses={
            401: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
    )
    def get_issuer_profile(account: Annotated[UUID, Depends(current_account)]):
        profile = profiles.get(account)
        if profile is None:
            raise ApiError(
                404, "ISSUER_PROFILE_NOT_FOUND", "Billing profile is not set up."
            )
        return profile

    @application.put(
        "/api/v1/issuer-profile",
        response_model=IssuerProfile,
        tags=["issuer-profile"],
        summary="Create or replace the account's billing profile",
        description=(
            "Save independently of invoice creation. Omitted fields reset to defaults. "
            "Incomplete profiles may be saved; this does not certify invoice readiness."
        ),
        responses={
            400: {"model": ErrorResponse},
            401: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
    )
    def put_issuer_profile(
        body: IssuerInput, account: Annotated[UUID, Depends(current_account)]
    ):
        return profiles.replace(account, body.model_dump(mode="json"))

    @application.patch(
        "/api/v1/issuer-profile",
        response_model=IssuerProfile,
        tags=["issuer-profile"],
        summary="Update selected billing profile fields",
        description=(
            "Omitted top-level fields remain unchanged. Supplied nested objects "
            "replace the entire object, with omitted nested values reset to defaults. "
            "Explicit null clears nullable fields. An empty object is a no-op."
        ),
        responses={
            400: {"model": ErrorResponse},
            401: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
    )
    def patch_issuer_profile(
        body: IssuerPatch, account: Annotated[UUID, Depends(current_account)]
    ):
        changes = body.model_dump(mode="json", include=body.model_fields_set)
        profile = profiles.patch(account, changes)
        if profile is None:
            raise ApiError(
                404, "ISSUER_PROFILE_NOT_FOUND", "Billing profile is not set up."
            )
        return profile

    if runtime.auth_mode in ("local", "oidc"):

        def mode_openapi():
            if application.openapi_schema is None:
                schema = get_openapi(
                    title=application.title,
                    version=application.version,
                    routes=application.routes,
                )
                schemes = schema["components"].pop("securitySchemes", {})
                schemes.pop("HTTPBearer", None)
                if session_auth is not None:
                    schemes["CookieSession"] = {
                        "type": "apiKey",
                        "in": "cookie",
                        "name": session_auth.session_cookie,
                        "description": "Opaque backend session from OIDC login.",
                    }
                if schemes:
                    schema["components"]["securitySchemes"] = schemes
                for path, operations in schema["paths"].items():
                    business = path.startswith("/api/v1/")
                    session_probe = path == "/api/auth/session"
                    logout = path in ("/api/auth/logout", "/api/auth/logout-all")
                    if not (business or session_probe or logout):
                        continue
                    for method, operation in operations.items():
                        if not isinstance(operation, dict):
                            continue
                        if session_auth is None:
                            operation.pop("security", None)
                            operation["responses"].pop("401", None)
                            operation["responses"]["403"] = local_forbidden
                            continue
                        operation["security"] = [{"CookieSession": []}]
                        if business:
                            operation["responses"].setdefault("401", session_required)
                        else:
                            operation["security"].append({})
                        if logout or (
                            business and method in ("post", "put", "patch", "delete")
                        ):
                            operation["responses"].setdefault("403", csrf_forbidden)
                            operation.setdefault("parameters", []).extend(
                                [
                                    {
                                        "name": "X-CSRF-Token",
                                        "in": "header",
                                        "required": not logout,
                                        "description": "Required with a session.",
                                        "schema": {"type": "string"},
                                    },
                                    {
                                        "name": "Origin",
                                        "in": "header",
                                        "required": True,
                                        "schema": {"type": "string"},
                                    },
                                ]
                            )
                application.openapi_schema = schema
            return application.openapi_schema

        error_body = {
            "application/json": {
                "schema": {"$ref": "#/components/schemas/ErrorResponse"}
            }
        }
        local_forbidden = {
            "description": "Local access is required.",
            "content": error_body,
        }
        session_required = {
            "description": "A valid session is required.",
            "content": error_body,
        }
        csrf_forbidden = {
            "description": "Invalid origin or CSRF token.",
            "content": error_body,
        }
        application.openapi = mode_openapi
    return application


app = create_app()
