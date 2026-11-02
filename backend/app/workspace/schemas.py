import re
from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BeforeValidator,
    EmailStr,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)

from app.profiles.schemas import BillingAddress, Contact, InputModel, Text

Currency = Literal["INR", "USD", "EUR", "GBP", "AUD", "CAD", "SGD"]
Rate = Annotated[str, Field(pattern=r"^(?:100(?:\.0{1,4})?|\d{1,2}(?:\.\d{1,4})?)$")]
GSTIN = Annotated[
    str, Field(pattern=r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
]
PAN = Annotated[str, Field(pattern=r"^[A-Z]{5}[0-9]{4}[A-Z]$")]


def calendar_date(value):
    if type(value) is date:
        return value
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Use a calendar date in YYYY-MM-DD format.")
    return value


ISODate = Annotated[date, BeforeValidator(calendar_date)]


class AccountPatch(InputModel):
    display_name: Text = ""


class Account(AccountPatch):
    id: UUID
    email: EmailStr | None
    settings_profile_id: UUID
    status: Literal["active"] = "active"
    created_at: datetime
    updated_at: datetime


class Retention(InputModel):
    mode: Literal["never_expire", "days"] = "never_expire"
    days: Annotated[int, Field(strict=True, ge=1, le=3650)] | None = None

    @model_validator(mode="after")
    def check_days(self):
        if (self.mode == "days") != (self.days is not None):
            raise ValueError("Supply days only when mode is days.")
        return self


class Preferences(InputModel):
    theme: Literal["system", "light", "dark"] = "system"


class SettingsPatch(InputModel):
    locale: Annotated[str, Field(pattern=r"^[a-z]{2}-[A-Z]{2}$")] = "en-IN"
    currency: Currency = "INR"
    date_format: Literal["DD/MM/YYYY", "MM/DD/YYYY", "YYYY-MM-DD"] = "DD/MM/YYYY"
    timezone: Annotated[str, Field(min_length=1, max_length=100)] = "Asia/Kolkata"
    default_invoice_template_id: Literal["standard-v1"] = "standard-v1"
    draft_retention: Retention = Field(default_factory=Retention)
    ui_preferences: Preferences = Field(default_factory=Preferences)

    @field_validator("timezone")
    @classmethod
    def timezone_exists(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError("Use an IANA timezone name.") from error
        return value


class Settings(SettingsPatch):
    id: UUID
    account_id: UUID
    created_at: datetime
    updated_at: datetime


class GST(InputModel):
    registered: StrictBool = False
    gstin: GSTIN | None = None
    default_tax_rate: Rate | None = None
    reverse_charge_applicable_by_default: StrictBool = False


class TaxProfileInput(InputModel):
    country: Literal["IN"] = "IN"
    tax_registration_type: Literal["unregistered", "gst_registered"] = "unregistered"
    pan: PAN | None = None
    gst: GST = Field(default_factory=GST)


class TaxProfilePatch(TaxProfileInput):
    pass


class TaxProfile(TaxProfileInput):
    id: UUID
    issuer_profile_id: UUID
    created_at: datetime
    updated_at: datetime


class ClientContact(Contact):
    name: Text | None = None


class ClientTaxInfo(InputModel):
    pan: PAN | None = None
    gstin: GSTIN | None = None


class MoneyBucket(InputModel):
    currency: Currency
    invoice_count: int = 0
    billed_amount: str = "0.00"
    paid_amount: str = "0.00"
    unpaid_amount: str = "0.00"


class ClientMetrics(InputModel):
    invoice_count: int = 0
    last_invoice_date: date | None = None
    currencies: list[MoneyBucket] = Field(default_factory=list)


class ClientInput(InputModel):
    display_name: Annotated[str, Field(min_length=1, max_length=200)]
    legal_name: Text | None = None
    entity_type: Literal["individual", "organization"] = "individual"
    billing_address: BillingAddress = Field(default_factory=BillingAddress)
    contact: ClientContact = Field(default_factory=ClientContact)
    tax_info: ClientTaxInfo = Field(default_factory=ClientTaxInfo)


class ClientPatch(ClientInput):
    display_name: Annotated[str, Field(min_length=1, max_length=200)] = ""


class Client(ClientInput):
    id: UUID
    account_id: UUID
    status: Literal["active", "archived"]
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime
    metrics: ClientMetrics = Field(default_factory=ClientMetrics)


class ClientPage(InputModel):
    items: list[Client]
    page: int
    page_size: int
    total: int


class ClientSummary(InputModel):
    total_clients: int
    active_clients: int
    archived_clients: int
    served_clients: int
