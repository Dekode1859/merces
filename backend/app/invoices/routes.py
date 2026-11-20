from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Response

from app.errors import ErrorResponse
from app.invoices.schemas import (
    Draft,
    DraftCreated,
    DraftInput,
    DraftPage,
    DraftPatch,
    FinalizeRequest,
    FinalizeResponse,
    Invoice,
    InvoicePage,
    InvoiceQuery,
    MoneySummary,
    PaidRequest,
    PaymentState,
    SummaryQuery,
)
from app.workspace.routes import AccountId


def invoice_router(service):
    router = APIRouter(
        prefix="/api/v1",
        tags=["invoices"],
        responses={
            code: {"model": ErrorResponse} for code in (400, 401, 404, 409, 422, 503)
        },
    )

    @router.get("/invoices/summary", response_model=MoneySummary)
    def invoice_summary(account: AccountId, scope: Annotated[SummaryQuery, Query()]):
        return service.summary(account, scope)

    @router.get("/dashboard/summary", response_model=MoneySummary)
    def dashboard_summary(account: AccountId, scope: Annotated[SummaryQuery, Query()]):
        return service.summary(account, scope)

    @router.get("/invoices", response_model=InvoicePage)
    def list_invoices(account: AccountId, filters: Annotated[InvoiceQuery, Query()]):
        return service.list_invoices(account, filters)

    @router.get("/clients/{client_id}/invoices", response_model=InvoicePage)
    def client_history(
        client_id: UUID, account: AccountId, filters: Annotated[InvoiceQuery, Query()]
    ):
        return service.list_invoices(account, filters, client_id)

    @router.post("/drafts", response_model=Draft, status_code=201)
    def create_draft(body: DraftInput, account: AccountId):
        return service.create_draft(account, body)

    @router.get("/drafts", response_model=DraftPage)
    def list_drafts(
        account: AccountId,
        page: Annotated[int, Query(ge=1)] = 1,
        page_size: Annotated[int, Query(ge=1, le=100)] = 25,
    ):
        return service.list_drafts(account, page, page_size)

    @router.get("/drafts/{draft_id}", response_model=Draft)
    def get_draft(draft_id: UUID, account: AccountId):
        return service.get_draft(account, draft_id)

    @router.patch("/drafts/{draft_id}", response_model=Draft)
    def patch_draft(draft_id: UUID, body: DraftPatch, account: AccountId):
        return service.patch_draft(account, draft_id, body)

    @router.delete("/drafts/{draft_id}", status_code=204)
    def delete_draft(draft_id: UUID, account: AccountId):
        service.delete_draft(account, draft_id)
        return Response(status_code=204)

    @router.post(
        "/drafts/{draft_id}/finalize", response_model=FinalizeResponse, status_code=201
    )
    def finalize_draft(
        draft_id: UUID,
        body: FinalizeRequest,
        account: AccountId,
        idempotency_key: Annotated[
            str, Header(min_length=1, max_length=200, pattern=r"^\S+$")
        ],
    ):
        return service.finalize(account, draft_id, idempotency_key, body)

    @router.get(
        "/drafts/{draft_id}/finalization", response_model=FinalizeResponse | None
    )
    def finalization_result(
        draft_id: UUID,
        account: AccountId,
        expected_revision: Annotated[int, Query(ge=1)],
        idempotency_key: Annotated[
            str, Header(min_length=1, max_length=200, pattern=r"^\S+$")
        ],
    ):
        return service.finalization_result(
            account, draft_id, idempotency_key, expected_revision
        )

    @router.get("/invoices/{invoice_id}", response_model=Invoice)
    def get_invoice(invoice_id: UUID, account: AccountId):
        return service.get_invoice(account, invoice_id)

    @router.get(
        "/invoices/{invoice_id}/pdf",
        response_class=Response,
        responses={
            200: {
                "content": {
                    "application/pdf": {
                        "schema": {"type": "string", "format": "binary"}
                    }
                },
                "description": "PDF rendered from the saved invoice snapshot",
            }
        },
    )
    def export_pdf(
        invoice_id: UUID,
        account: AccountId,
        template_id: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    ):
        content, number = service.export_pdf(account, invoice_id, template_id)
        return Response(
            content,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="invoice-{number}.pdf"',
                "Cache-Control": "private, no-store",
            },
        )

    @router.post("/invoices/{invoice_id}/mark-paid", response_model=PaymentState)
    def mark_paid(invoice_id: UUID, body: PaidRequest, account: AccountId):
        return service.payment(account, invoice_id, body.paid_date)

    @router.post("/invoices/{invoice_id}/mark-unpaid", response_model=PaymentState)
    def mark_unpaid(invoice_id: UUID, account: AccountId):
        return service.payment(account, invoice_id, None)

    @router.post(
        "/invoices/{invoice_id}/create-draft",
        response_model=DraftCreated,
        status_code=201,
    )
    def create_from_invoice(
        invoice_id: UUID,
        account: AccountId,
        idempotency_key: Annotated[
            str, Header(min_length=1, max_length=200, pattern=r"^\S+$")
        ],
    ):
        return service.create_from_invoice(account, invoice_id, idempotency_key)

    return router
