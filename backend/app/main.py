import os
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException

from app.assets import AssetRepository, asset_router
from app.auth import SupabaseIdentityVerifier, current_account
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
from app.workspace.repository import WorkspaceRepository
from app.workspace.routes import workspace_router


def create_app(
    *,
    database_url: str | None = None,
    supabase_url: str | None = None,
    runtime: Runtime | None = None,
) -> FastAPI:
    configuration_error = None
    if runtime is None:
        if database_url is not None or supabase_url is not None:
            # Explicit dependency construction is used by contract/integration tests.
            runtime = Runtime("production", database_url or "", supabase_url or "")
        else:
            try:
                runtime = Runtime.environment(os.environ)
            except RuntimeError as error:
                configuration_error = str(error)
                runtime = Runtime("unconfigured")

    @asynccontextmanager
    async def lifespan(application):
        if configuration_error:
            raise RuntimeError(configuration_error)
        yield

    application = FastAPI(title="merces API", version="0.1.0", lifespan=lifespan)
    application.state.configuration_error = configuration_error
    application.add_exception_handler(ApiError, api_error_handler)
    application.add_exception_handler(RequestValidationError, validation_error_handler)
    application.add_exception_handler(HTTPException, http_error_handler)
    if runtime.mode == "development":
        from app.development.identity import DevelopmentIdentityProvider
        from app.development.repositories import (
            LocalAssets,
            LocalProfiles,
            LocalWorkspace,
        )
        from app.development.storage import LocalStore

        if not runtime.local_path or not runtime.subject or not runtime.signing_key:
            raise RuntimeError(
                "Development requires explicit storage and identity configuration."
            )
        store = LocalStore(runtime.local_path)
        profiles: Profiles = LocalProfiles(store)
        accounts = LocalWorkspace(store)
        assets = LocalAssets(store)
        invoices = store
        verifier = DevelopmentIdentityProvider(runtime.signing_key, runtime.subject)
        application.include_router(verifier.router())
    else:
        if runtime.local_path or runtime.subject or runtime.signing_key:
            raise RuntimeError(
                "Production refuses development storage and identity configuration."
            )
        database = PostgresDatabase(runtime.database_url)
        profiles = PostgresProfiles(database)
        accounts = WorkspaceRepository(database)
        assets = AssetRepository(database)
        invoices = InvoiceRepository(database)
        verifier = SupabaseIdentityVerifier(runtime.supabase_url)
    application.state.accounts = accounts
    application.state.identity_verifier = verifier
    application.include_router(asset_router(assets))
    application.include_router(workspace_router(accounts))
    application.include_router(invoice_router(InvoiceService(invoices)))
    origins = [
        origin.strip()
        for origin in os.getenv("ALLOWED_ORIGINS", "").split(",")
        if origin.strip()
    ]
    if origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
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

    return application


app = create_app()
