from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StrictBool

from app.profiles.schemas import (
    BillingAddress,
    Branding,
    InputModel,
    IssuerInput,
    PaymentDetails,
)
from app.workspace.schemas import (
    ClientContact,
    ClientInput,
    Currency,
    ISODate,
    MoneyBucket,
    Rate,
)

Quantity = Annotated[str, Field(pattern=r"^\d{1,9}(?:\.\d{1,6})?$")]
Price = Annotated[str, Field(pattern=r"^\d{1,12}(?:\.\d{1,4})?$")]


class LineInput(InputModel):
    description: Annotated[str, Field(max_length=3000)] = ""
    billing_mode: Literal["quantity", "hours"] = "quantity"
    quantity_value: Quantity | None = None
    unit_rate: Price | None = None
    sac_code: Annotated[str, Field(pattern=r"^\d{4,8}$")] | None = None


class Line(LineInput):
    id: UUID
    position: int
    line_total: str


class InvoiceTax(InputModel):
    enabled: StrictBool = False
    rate: Rate | None = None
    reverse_charge: StrictBool = False
    place_of_supply: Annotated[str, Field(pattern=r"^\d{2}$")] | None = None


class TaxComponents(InputModel):
    cgst: str = "0.00"
    sgst: str = "0.00"
    igst: str = "0.00"


class Totals(InputModel):
    subtotal: str
    taxable_total: str
    tax_total: str
    grand_total: str
    tax_components: TaxComponents


class DraftInput(InputModel):
    client_id: UUID | None = None
    issue_date: ISODate | None = None
    due_date: ISODate | None = None
    currency: Currency | None = None
    notes: Annotated[str, Field(max_length=10000)] | None = None
    tax: InvoiceTax | None = None
    template_id: Literal["standard-v1"] = "standard-v1"
    overrides: Annotated[dict[str, str | None], Field(max_length=100)] = Field(
        default_factory=dict
    )
    line_items: Annotated[list[LineInput], Field(max_length=500)] = Field(
        default_factory=list
    )


class DraftPatch(DraftInput):
    currency: Currency = "INR"
    tax: InvoiceTax = Field(default_factory=InvoiceTax)
    expected_revision: Annotated[int, Field(strict=True, ge=1)]


class Draft(DraftInput, Totals):
    id: UUID
    account_id: UUID
    issuer_profile_id: UUID | None
    currency: Currency
    tax: InvoiceTax
    line_items: list[Line]
    status: Literal["draft"] = "draft"
    revision: int
    resolved_issuer: IssuerInput | None
    resolved_client: ClientInput | None
    created_at: datetime
    updated_at: datetime
    last_autosaved_at: datetime


class DraftPage(InputModel):
    items: list[Draft]
    page: int
    page_size: int
    total: int


class TaxIdentifiers(InputModel):
    pan: str | None = None
    gstin: str | None = None
    tax_registration_type: Literal["unregistered", "gst_registered"] | None = None


class ClientSnapshot(InputModel):
    name: str
    legal_name: str | None = None
    address: BillingAddress
    contact: ClientContact
    tax_identifiers: TaxIdentifiers


class IssuerSnapshot(ClientSnapshot):
    payment_details: PaymentDetails
    branding: Branding


class Invoice(Totals):
    id: UUID
    account_id: UUID
    issuer_profile_id: UUID
    client_id: UUID
    invoice_number: int
    invoice_number_display: str
    financial_year: str
    currency: Currency
    issue_date: date
    due_date: date | None
    notes: str | None
    issuer_snapshot: IssuerSnapshot
    client_snapshot: ClientSnapshot
    line_items: list[Line]
    tax: InvoiceTax
    template_id: Literal["standard-v1"]
    template_version: Literal[1] = 1
    payment_status: Literal["paid", "unpaid"] = "unpaid"
    paid_date: date | None = None
    finalized_at: datetime
    created_by_user_id: UUID


class FinalizeRequest(InputModel):
    expected_revision: Annotated[int, Field(strict=True, ge=1)]


class FinalizeResponse(InputModel):
    invoice_id: UUID
    invoice: Invoice


class PaidRequest(InputModel):
    paid_date: ISODate


class PaymentState(InputModel):
    invoice_id: UUID
    payment_status: Literal["paid", "unpaid"]
    paid_date: date | None


class DraftCreated(InputModel):
    draft_id: UUID


class InvoicePage(InputModel):
    items: list[Invoice]
    page: int
    page_size: int
    total: int


class InvoiceQuery(InputModel):
    from_date: ISODate | None = Field(default=None, alias="from")
    to_date: ISODate | None = Field(default=None, alias="to")
    payment_status: Literal["paid", "unpaid"] | None = None
    client_id: UUID | None = None
    currency: Currency | None = None
    search: Annotated[str, Field(max_length=200)] = ""
    sort: Literal[
        "issue_date",
        "-issue_date",
        "invoice_number",
        "-invoice_number",
        "amount",
        "-amount",
        "-finalized_at",
    ] = "-issue_date"
    page: Annotated[int, Field(ge=1)] = 1
    page_size: Annotated[int, Field(ge=1, le=100)] = 25


class SummaryQuery(InputModel):
    from_date: ISODate | None = Field(default=None, alias="from")
    to_date: ISODate | None = Field(default=None, alias="to")
    currency: Currency | None = None


class MoneySummary(InputModel):
    from_date: date = Field(alias="from")
    to_date: date = Field(alias="to")
    currencies: list[MoneyBucket]
    invoice_count: int
    clients_served: int
    services_billed: int
