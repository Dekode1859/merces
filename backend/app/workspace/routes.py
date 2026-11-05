from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app.auth import current_account
from app.errors import ErrorResponse
from app.locations import IndianState, india_locations
from app.workspace.repository import WorkspaceRepository
from app.workspace.schemas import (
    Account,
    AccountPatch,
    Client,
    ClientInput,
    ClientPage,
    ClientPatch,
    ClientSummary,
    Settings,
    SettingsPatch,
    TaxProfile,
    TaxProfileInput,
    TaxProfilePatch,
)

AccountId = Annotated[UUID, Depends(current_account)]


def workspace_router(repository: WorkspaceRepository) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1",
        tags=["workspace"],
        responses={
            code: {"model": ErrorResponse} for code in (400, 401, 404, 422, 503)
        },
    )

    @router.get("/locations/india", response_model=list[IndianState])
    def get_india_locations(account: AccountId):
        return india_locations()

    @router.get("/clients/summary", response_model=ClientSummary)
    def client_summary(account: AccountId):
        return repository.client_summary(account)

    @router.get("/clients", response_model=ClientPage)
    def list_clients(
        account: AccountId,
        status: Literal["active", "archived", "all"] = "active",
        search: Annotated[str, Query(max_length=200)] = "",
        sort: Literal[
            "display_name", "-display_name", "created_at", "-created_at"
        ] = "display_name",
        page: Annotated[int, Query(ge=1)] = 1,
        page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    ):
        return repository.clients(
            account,
            status=status,
            search=search,
            sort=sort,
            page=page,
            page_size=page_size,
        )

    @router.post("/clients", response_model=Client, status_code=201)
    def create_client(body: ClientInput, account: AccountId):
        return repository.create_client(account, body.model_dump(mode="json"))

    @router.get("/clients/{client_id}", response_model=Client)
    def get_client(client_id: UUID, account: AccountId):
        return repository.client(account, client_id)

    @router.patch("/clients/{client_id}", response_model=Client)
    def patch_client(client_id: UUID, body: ClientPatch, account: AccountId):
        return repository.client(
            account,
            client_id,
            body.model_dump(mode="json", include=body.model_fields_set),
        )

    @router.delete("/clients/{client_id}", status_code=204)
    def delete_client(client_id: UUID, account: AccountId):
        repository.delete_client(account, client_id)
        return Response(status_code=204)

    @router.post("/clients/{client_id}/archive", response_model=Client)
    def archive_client(client_id: UUID, account: AccountId):
        return repository.client_state(account, client_id, archive=True)

    @router.post("/clients/{client_id}/restore", response_model=Client)
    def restore_client(client_id: UUID, account: AccountId):
        return repository.client_state(account, client_id, archive=False)

    @router.get("/me", response_model=Account)
    def get_me(account: AccountId):
        return repository.account(account)

    @router.patch("/me", response_model=Account)
    def patch_me(body: AccountPatch, account: AccountId):
        return repository.account(account, body.model_dump(exclude_unset=True))

    @router.get("/settings", response_model=Settings)
    def get_settings(account: AccountId):
        return repository.settings(account)

    @router.patch("/settings", response_model=Settings)
    def patch_settings(body: SettingsPatch, account: AccountId):
        return repository.settings(
            account, body.model_dump(mode="json", include=body.model_fields_set)
        )

    @router.get("/tax-profile", response_model=TaxProfile)
    def get_tax_profile(account: AccountId):
        return repository.tax_profile(account)

    @router.put("/tax-profile", response_model=TaxProfile)
    def put_tax_profile(body: TaxProfileInput, account: AccountId):
        return repository.tax_profile(account, body.model_dump(mode="json"))

    @router.patch("/tax-profile", response_model=TaxProfile)
    def patch_tax_profile(body: TaxProfilePatch, account: AccountId):
        return repository.tax_profile(
            account,
            body.model_dump(mode="json", include=body.model_fields_set),
            patch=True,
        )

    return router
