import json
from copy import deepcopy
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from uuid import uuid4
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from app.errors import ApiError, FieldError
from app.invoices.calculations import calculate, money
from app.invoices.schemas import (
    DraftInput,
    FinalizeResponse,
    Invoice,
    InvoiceQuery,
    InvoiceTax,
    LineInput,
)
from app.profiles.schemas import IssuerInput
from app.workspace.schemas import (
    ClientInput,
    ClientPatch,
    SettingsPatch,
    TaxProfileInput,
)


def tax_defaults(profile):
    gst = profile["data"]["gst"] if profile else {}
    return InvoiceTax(
        enabled=gst.get("registered", False),
        rate=gst.get("default_tax_rate"),
        reverse_charge=gst.get("reverse_charge_applicable_by_default", False),
    ).model_dump(mode="json")


def resolve_party(data, model, overrides, party):
    validator = ClientPatch if data is None and model is ClientInput else model
    result = deepcopy(data if data is not None else validator().model_dump(mode="json"))
    for path, value in overrides.items():
        parts = path.split(".")
        if parts[0] != party:
            continue
        target = result
        for part in parts[1:-1]:
            if part not in target or not isinstance(target[part], dict):
                raise ApiError(
                    422, "INVALID_OVERRIDE", f"Unknown override field: {path}"
                )
            target = target[part]
        if (
            len(parts) < 2
            or parts[-1] not in target
            or isinstance(target[parts[-1]], dict)
        ):
            raise ApiError(422, "INVALID_OVERRIDE", f"Unknown override field: {path}")
        target[parts[-1]] = value
    if data is None and model is ClientInput and "client.display_name" not in overrides:
        result.pop("display_name", None)
    try:
        validated = validator.model_validate(result).model_dump(mode="json")
    except ValidationError as error:
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            "Correct invoice field overrides.",
            [
                FieldError(
                    path=f"overrides.{party}." + ".".join(map(str, item["loc"])),
                    code=item["type"].upper(),
                    message=item["msg"],
                )
                for item in error.errors()
            ],
        ) from error
    return validated if data is not None else None


class InvoiceService:
    def __init__(self, repository):
        self.repository = repository

    @staticmethod
    def view(transaction, account, row):
        issuer, tax_profile, client = transaction.context(account, row["client_id"])
        overrides = row["data"]["overrides"]
        if any(
            not (path.startswith("issuer.") or path.startswith("client."))
            for path in overrides
        ):
            raise ApiError(
                422,
                "INVALID_OVERRIDE",
                "Override paths must start with issuer. or client.",
            )
        resolved_issuer = resolve_party(
            issuer["data"] if issuer else None, IssuerInput, overrides, "issuer"
        )
        resolved_client = resolve_party(
            client["data"] if client else None, ClientInput, overrides, "client"
        )
        gstin = tax_profile["data"]["gst"].get("gstin") if tax_profile else None
        tax = (
            tax_defaults(tax_profile)
            if row["data"].get("tax_from_profile")
            else row["data"]["tax"]
        )
        lines, totals = calculate(row["line_items"], tax, gstin[:2] if gstin else None)
        draft = {
            **{
                key: value
                for key, value in row["data"].items()
                if key != "tax_from_profile"
            },
            "tax": tax,
            **totals,
            "id": row["id"],
            "account_id": account,
            "issuer_profile_id": issuer["id"] if issuer else None,
            "client_id": row["client_id"],
            "line_items": lines,
            "revision": row["revision"],
            "status": "draft",
            "resolved_issuer": resolved_issuer,
            "resolved_client": resolved_client,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "last_autosaved_at": row["updated_at"],
        }
        draft["finalization_errors"] = InvoiceService.finalization_errors(
            draft, tax_profile
        )
        return draft

    def create_draft(self, account, body: DraftInput):
        with self.repository.transaction() as transaction:
            settings = SettingsPatch.model_validate(transaction.settings(account))
            data = body.model_dump(mode="json")
            issuer, tax, client = transaction.context(
                account, data["client_id"], lock=True
            )
            if client and client["status"] == "archived":
                raise ApiError(
                    409, "CLIENT_ARCHIVED", "Restore the client before selecting it."
                )
            if "issue_date" not in body.model_fields_set:
                data["issue_date"] = (
                    datetime.now(ZoneInfo(settings.timezone)).date().isoformat()
                )
            data["tax_from_profile"] = data["tax"] is None
            if data["tax_from_profile"]:
                data["tax"] = tax_defaults(tax)
            row = transaction.save_draft(
                account, data, issuer["id"] if issuer else None
            )
            return self.view(transaction, account, row)

    def get_draft(self, account, draft_id):
        with self.repository.transaction() as transaction:
            return self.view(transaction, account, transaction.draft(account, draft_id))

    def patch_draft(self, account, draft_id, body):
        with self.repository.transaction() as transaction:
            row = transaction.draft(account, draft_id, lock=True)
            if row["revision"] != body.expected_revision:
                raise ApiError(
                    409, "STALE_DRAFT_REVISION", "Load the latest draft before saving."
                )
            changes = body.model_dump(
                mode="json", include=body.model_fields_set - {"expected_revision"}
            )
            data = {
                **row["data"],
                "client_id": str(row["client_id"]) if row["client_id"] else None,
                "line_items": row["line_items"],
                **changes,
            }
            if "tax" in changes:
                data["tax_from_profile"] = False
            if data["tax"] is None:
                raise ApiError(
                    422,
                    "VALIDATION_ERROR",
                    "Tax cannot be null on a saved draft.",
                )
            issuer, _, client = transaction.context(
                account, data["client_id"], lock=True
            )
            if "client_id" in changes and client and client["status"] == "archived":
                raise ApiError(
                    409, "CLIENT_ARCHIVED", "Restore the client before selecting it."
                )
            row = transaction.save_draft(
                account, data, issuer["id"] if issuer else None, draft_id=draft_id
            )
            return self.view(transaction, account, row)

    def delete_draft(self, account, draft_id):
        with self.repository.transaction() as transaction:
            transaction.delete_draft(account, draft_id)

    def list_drafts(self, account, page, page_size):
        with self.repository.transaction() as transaction:
            ids, total = transaction.draft_ids(account, page, page_size)
            return {
                "items": [
                    self.view(
                        transaction, account, transaction.draft(account, draft_id)
                    )
                    for draft_id in ids
                ],
                "total": total,
                "page": page,
                "page_size": page_size,
            }

    @staticmethod
    def finalization_errors(draft, tax_profile):
        errors = []

        def required(path, valid, message):
            if not valid:
                errors.append(FieldError(path=path, code="REQUIRED", message=message))

        required(
            "issuer_profile_id", draft["resolved_issuer"], "Set up the seller profile."
        )
        required("client_id", draft["resolved_client"], "Select a saved client.")
        required("issue_date", draft["issue_date"], "Enter an issue date.")
        for party in ("issuer", "client"):
            data = draft[f"resolved_{party}"]
            if data:
                required(
                    f"{party}.display_name",
                    data["display_name"],
                    "Enter the party name.",
                )
                for field in ("line1", "city", "country"):
                    required(
                        f"{party}.billing_address.{field}",
                        data["billing_address"][field],
                        "Enter the billing address.",
                    )
        required("line_items", draft["line_items"], "Add at least one line item.")
        for index, line in enumerate(draft["line_items"]):
            required(
                f"line_items.{index}.description",
                line["description"],
                "Describe the billed service.",
            )
            required(
                f"line_items.{index}.quantity_value",
                Decimal(line["quantity_value"] or "0") > 0,
                "Quantity or hours must be greater than zero.",
            )
            required(
                f"line_items.{index}.unit_rate",
                line["unit_rate"] is not None,
                "Enter the unit rate.",
            )
        if (
            draft["due_date"]
            and draft["issue_date"]
            and draft["due_date"] < draft["issue_date"]
        ):
            errors.append(
                FieldError(
                    path="due_date",
                    code="INVALID_DATE",
                    message="Due date cannot precede the issue date.",
                )
            )
        tax = draft["tax"]
        if tax["enabled"]:
            gst = tax_profile["data"]["gst"] if tax_profile else {}
            required(
                "tax_profile.gst.gstin",
                gst.get("registered") and gst.get("gstin"),
                "GST tax requires a registered issuer and GSTIN.",
            )
            required(
                "tax.rate", tax["rate"] is not None, "Select the invoice tax rate."
            )
            required(
                "tax.place_of_supply",
                tax["place_of_supply"],
                "Enter the Indian place-of-supply state code.",
            )
            for index, line in enumerate(draft["line_items"]):
                required(
                    f"line_items.{index}.sac_code",
                    line["sac_code"],
                    "Enter the service accounting code for a GST invoice.",
                )
            for party in ("issuer", "client"):
                data = draft[f"resolved_{party}"]
                if data:
                    required(
                        f"{party}.billing_address.country",
                        data["billing_address"]["country"] == "IN",
                        "Domestic GST mode requires an Indian address.",
                    )
        elif tax["reverse_charge"]:
            errors.append(
                FieldError(
                    path="tax.reverse_charge",
                    code="INCONSISTENT",
                    message="Reverse charge requires enabled tax.",
                )
            )
        return errors

    @staticmethod
    def validate_finalization(draft, tax_profile):
        errors = InvoiceService.finalization_errors(draft, tax_profile)
        if errors:
            raise ApiError(
                422,
                "FINALIZATION_BLOCKED",
                "Complete the invoice's required fields.",
                errors,
            )

    @staticmethod
    def fingerprint(operation, resource_id, body):
        encoded = json.dumps(
            [operation, str(resource_id), body], sort_keys=True, separators=(",", ":")
        )
        return sha256(encoded.encode()).hexdigest()

    def finalization_result(self, account, draft_id, key, revision):
        fingerprint = self.fingerprint(
            "finalize", str(draft_id), {"expected_revision": revision}
        )
        with self.repository.transaction() as transaction:
            replay = transaction.replay(account, key, fingerprint)
            if replay is None:
                return None
            return {
                "invoice_id": replay["invoice_id"],
                "invoice": transaction.invoice(account, replay["invoice_id"]),
            }

    def finalize(self, account, draft_id, key, body):
        # REST commits detect account changes after reading context. Rebuild the
        # command only when the database confirms this attempt wrote nothing.
        # Never retry ambiguous network errors or stale user-supplied revisions.
        for attempt in range(8):
            try:
                return self._finalize(account, draft_id, key, body)
            except ApiError as error:
                if error.code != "CONCURRENT_ACCOUNT_CHANGE" or attempt == 7:
                    raise

    def _finalize(self, account, draft_id, key, body):
        fingerprint = self.fingerprint(
            "finalize", draft_id, body.model_dump(mode="json")
        )
        with self.repository.transaction() as transaction:
            replay = transaction.replay(account, key, fingerprint)
            if replay is not None:
                return replay
            row = transaction.draft(account, draft_id, lock=True)
            if row["revision"] != body.expected_revision:
                raise ApiError(
                    409,
                    "STALE_DRAFT_REVISION",
                    "Finalize the latest saved draft revision.",
                )
            issuer, tax_profile, customer = transaction.context(
                account, row["client_id"], lock=True
            )
            draft = self.view(transaction, account, row)
            self.validate_finalization(draft, tax_profile)
            transaction.validate_branding(account, draft["resolved_issuer"]["branding"])
            issue_date = date.fromisoformat(draft["issue_date"])
            year = issue_date.year if issue_date.month >= 4 else issue_date.year - 1
            financial_year = f"{year}-{(year + 1) % 100:02d}"
            number = transaction.next_number(issuer["id"], financial_year)
            if len(str(number)) > 16:
                raise ApiError(
                    409,
                    "INVOICE_SEQUENCE_EXHAUSTED",
                    "The financial-year sequence is exhausted.",
                )
            seller = draft["resolved_issuer"]
            client = draft["resolved_client"]
            tax_data = (
                tax_profile["data"]
                if tax_profile
                else TaxProfileInput().model_dump(mode="json")
            )
            invoice = {
                **{
                    name: draft[name]
                    for name in (
                        "issue_date",
                        "due_date",
                        "notes",
                        "tax",
                        "template_id",
                        "subtotal",
                        "taxable_total",
                        "tax_total",
                        "grand_total",
                        "tax_components",
                    )
                },
                "id": str(uuid4()),
                "account_id": str(account),
                "issuer_profile_id": str(issuer["id"]),
                "client_id": str(customer["id"]),
                "invoice_number": number,
                "invoice_number_display": f"{number:03d}",
                "financial_year": financial_year,
                "issuer_snapshot": {
                    "name": seller["display_name"],
                    "legal_name": seller["legal_name"],
                    "address": seller["billing_address"],
                    "contact": seller["contact"],
                    "tax_identifiers": {
                        "pan": tax_data["pan"],
                        "gstin": tax_data["gst"]["gstin"],
                        "tax_registration_type": tax_data["tax_registration_type"],
                    },
                    "payment_details": seller["payment_details"],
                    "branding": seller["branding"],
                },
                "client_snapshot": {
                    "name": client["display_name"],
                    "legal_name": client["legal_name"],
                    "address": client["billing_address"],
                    "contact": client["contact"],
                    "tax_identifiers": client["tax_info"],
                },
                "line_items": [
                    {**line, "id": str(uuid4())} for line in draft["line_items"]
                ],
                "finalized_at": datetime.now(UTC).isoformat(),
                "created_by_user_id": str(account),
            }
            invoice = Invoice.model_validate(invoice).model_dump(mode="json")
            transaction.issue(account, draft_id, invoice)
            result = FinalizeResponse(
                invoice_id=invoice["id"], invoice=invoice
            ).model_dump(mode="json")
            transaction.remember(account, key, fingerprint, result)
            return result

    def get_invoice(self, account, invoice_id):
        with self.repository.transaction() as transaction:
            return transaction.invoice(account, invoice_id)

    def export_pdf(self, account, invoice_id, template_id=None):
        from app.invoices.pdf import render_invoice

        with self.repository.transaction() as transaction:
            invoice = Invoice.model_validate(
                transaction.invoice(account, invoice_id)
            ).model_dump(mode="json")
            images = transaction.asset_images(
                account, invoice["issuer_snapshot"]["branding"]
            )
        return (
            render_invoice(invoice, images, template_id=template_id),
            invoice["invoice_number_display"],
        )

    def payment(self, account, invoice_id, paid_date):
        with self.repository.transaction() as transaction:
            return transaction.payment(account, invoice_id, paid_date)

    @staticmethod
    def historical_overrides(prefix, historical, current):
        changes = {}
        for key, value in historical.items():
            path = f"{prefix}.{key}"
            if isinstance(value, dict):
                changes.update(
                    InvoiceService.historical_overrides(
                        path, value, current.get(key, {})
                    )
                )
            elif value != current.get(key):
                changes[path] = value
        return changes

    def create_from_invoice(self, account, invoice_id, key):
        fingerprint = self.fingerprint("create-draft", invoice_id, {})
        with self.repository.transaction() as transaction:
            replay = transaction.replay(account, key, fingerprint)
            if replay is not None:
                return replay
            invoice = transaction.invoice(account, invoice_id)
            issuer, _, client = transaction.context(
                account, invoice["client_id"], lock=True
            )
            if not issuer:
                raise ApiError(
                    422, "ISSUER_PROFILE_NOT_FOUND", "Set up a billing profile."
                )
            if client["status"] == "archived":
                raise ApiError(
                    409,
                    "CLIENT_ARCHIVED",
                    "Restore the client before creating a new draft.",
                )
            settings = SettingsPatch.model_validate(transaction.settings(account))
            today = datetime.now(ZoneInfo(settings.timezone)).date()
            previous_due = (
                date.fromisoformat(invoice["due_date"]) if invoice["due_date"] else None
            )
            previous_issue = date.fromisoformat(invoice["issue_date"])
            overrides = {}
            for party, current in (
                ("issuer", issuer["data"]),
                ("client", client["data"]),
            ):
                old = invoice[f"{party}_snapshot"]
                values = {
                    "display_name": old["name"],
                    "legal_name": old["legal_name"],
                    "billing_address": old["address"],
                    "contact": old["contact"],
                }
                if party == "issuer":
                    values["contact"] = {
                        key: old["contact"].get(key) for key in ("email", "phone")
                    }
                    values.update(
                        payment_details=old["payment_details"], branding=old["branding"]
                    )
                else:
                    values["tax_info"] = {
                        key: old["tax_identifiers"].get(key) for key in ("pan", "gstin")
                    }
                overrides.update(self.historical_overrides(party, values, current))
            body = DraftInput(
                client_id=invoice["client_id"],
                issue_date=today,
                due_date=today + (previous_due - previous_issue)
                if previous_due
                else None,
                notes=invoice["notes"],
                tax=invoice["tax"],
                template_id=invoice["template_id"],
                overrides=overrides,
                line_items=[
                    {
                        key: value
                        for key, value in line.items()
                        if key in LineInput.model_fields
                    }
                    for line in invoice["line_items"]
                ],
            )
            row = transaction.save_draft(
                account, body.model_dump(mode="json"), issuer["id"]
            )
            self.view(transaction, account, row)
            result = {"draft_id": str(row["id"])}
            transaction.remember(account, key, fingerprint, result)
            return result

    @staticmethod
    def validate_range(filters):
        if (
            filters.from_date
            and filters.to_date
            and filters.from_date > filters.to_date
        ):
            raise ApiError(
                422,
                "INVALID_DATE_RANGE",
                "The from date must not be after the to date.",
            )

    def list_invoices(self, account, filters, client_id=None):
        self.validate_range(filters)
        with self.repository.transaction() as transaction:
            if client_id is not None:
                transaction.require_client(account, client_id)
                filters = filters.model_copy(update={"client_id": client_id})
            ids, total = transaction.invoice_ids(account, filters)
            return {
                "items": [
                    transaction.invoice(account, invoice_id) for invoice_id in ids
                ],
                "total": total,
                "page": filters.page,
                "page_size": filters.page_size,
            }

    def summary(self, account, scope):
        with self.repository.transaction() as transaction:
            settings = SettingsPatch.model_validate(transaction.settings(account))
            today = datetime.now(ZoneInfo(settings.timezone)).date()
            end = scope.to_date or today
            start = scope.from_date or end.replace(day=1)
            filters = InvoiceQuery.model_validate({"from": start, "to": end})
            self.validate_range(filters)
            rows = transaction.report_rows(account, filters)
        return {
            "from": start,
            "to": end,
            "invoice_count": len(rows),
            "clients_served": len({row["client_id"] for row in rows}),
            "services_billed": sum(row["services"] for row in rows),
            **{
                name: money(
                    sum(
                        (
                            row["grand_total"]
                            for row in rows
                            if status is None or row["payment_status"] == status
                        ),
                        Decimal(0),
                    )
                )
                for name, status in (
                    ("billed_amount", None),
                    ("paid_amount", "paid"),
                    ("unpaid_amount", "unpaid"),
                )
            },
        }
