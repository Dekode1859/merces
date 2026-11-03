from app.errors import ApiError, FieldError
from app.workspace.schemas import TaxProfileInput


def tax_profile_data(current, changes, patch):
    data = {**(current if patch else {}), **changes}
    data = TaxProfileInput.model_validate(data).model_dump(mode="json")
    if data["gst"]["registered"] and not data["gst"]["gstin"]:
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            "Supply the registered GSTIN.",
            [
                FieldError(
                    path="gst.gstin",
                    code="REQUIRED",
                    message="GSTIN cannot be blank.",
                )
            ],
        )
    if data["gst"]["registered"] != (data["tax_registration_type"] == "gst_registered"):
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            "GST registration fields disagree.",
            [
                FieldError(
                    path="tax_registration_type",
                    code="INCONSISTENT",
                    message="Match GST registration status.",
                )
            ],
        )
    return data
