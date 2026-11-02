from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

Text = Annotated[str, Field(max_length=200)]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class BillingAddress(InputModel):
    line1: Text = ""
    line2: Text | None = None
    city: Text = ""
    state: Text = ""
    postal_code: Annotated[str, Field(max_length=30)] = ""
    country: Annotated[str, Field(pattern=r"^[A-Z]{2}$")] = "IN"


class Contact(InputModel):
    email: EmailStr | None = None
    phone: Annotated[str, Field(max_length=50)] | None = None

    @field_validator("email", "phone", mode="before")
    @classmethod
    def empty_contact_is_absent(cls, value):
        return None if isinstance(value, str) and not value.strip() else value


class PaymentDetails(InputModel):
    account_name: Text | None = None
    bank_name: Text | None = None
    account_number: Text | None = None
    ifsc: Text | None = None
    upi_id: Text | None = None
    swift_code: Text | None = None
    international_payment_notes: Annotated[str, Field(max_length=1000)] | None = None


class Branding(InputModel):
    logo_asset_id: UUID | None = None
    signature_asset_id: UUID | None = None


class IssuerInput(InputModel):
    """Incomplete billing details are saveable; issuance validates completeness."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "display_name": "Example Consulting",
                    "legal_name": "Example Professional",
                    "entity_type": "individual",
                    "billing_address": {
                        "line1": "12 Example Road",
                        "city": "Delhi",
                        "state": "Delhi",
                        "postal_code": "110001",
                        "country": "IN",
                    },
                    "contact": {"email": "billing@example.com"},
                    "payment_details": {"upi_id": "example@bank"},
                }
            ]
        }
    )

    display_name: Text = ""
    legal_name: Text | None = None
    entity_type: Literal["individual", "organization"] = "individual"
    billing_address: BillingAddress = Field(default_factory=BillingAddress)
    contact: Contact = Field(default_factory=Contact)
    payment_details: PaymentDetails = Field(default_factory=PaymentDetails)
    branding: Branding = Field(default_factory=Branding)
    default_template_id: Literal["standard-v1"] = "standard-v1"


class IssuerProfile(IssuerInput):
    model_config = ConfigDict(json_schema_extra={})

    id: UUID
    account_id: UUID
    tax_profile_id: UUID | None = None
    status: Literal["active"] = "active"
    created_at: datetime
    updated_at: datetime


class IssuerPatch(IssuerInput):
    """Omitted fields stay unchanged; supplied nested objects replace in full."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"contact": {"email": "new@example.com"}}]}
    )
