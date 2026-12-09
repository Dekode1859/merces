from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException


class FieldError(BaseModel):
    path: str
    code: str
    message: str


class ErrorResponse(BaseModel):
    code: str
    message: str
    errors: list[FieldError] | None = None


class ApiError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        errors: list[FieldError] | None = None,
    ):
        self.status = status
        self.code = code
        self.message = message
        self.errors = errors


async def api_error_handler(request: Request, error: ApiError) -> JSONResponse:
    bearer_auth = getattr(request.app.state, "session_auth", None) is None
    headers = (
        {"WWW-Authenticate": "Bearer"} if error.status == 401 and bearer_auth else None
    )
    return JSONResponse(
        status_code=error.status,
        content=ErrorResponse(
            code=error.code, message=error.message, errors=error.errors
        ).model_dump(exclude_none=True),
        headers=headers,
    )


async def validation_error_handler(
    request: Request, error: RequestValidationError
) -> JSONResponse:
    def message(item):
        if item["type"] == "string_pattern_mismatch":
            field = str(item["loc"][-1])
            return {
                "pan": (
                    "Use 5 uppercase letters, 4 digits, then 1 uppercase letter "
                    "(for example, ABCDE1234F)."
                ),
                "gstin": "Use a 15-character GSTIN, such as 27ABCDE1234F1Z5.",
                "default_tax_rate": (
                    "Enter a rate from 0 to 100, with up to 4 decimal places."
                ),
                "country": "Use a two-letter uppercase country code, such as IN.",
            }.get(field, "Check the format of this value.")
        return item["msg"]

    fields = [
        FieldError(
            path=".".join(str(part) for part in item["loc"] if part != "body"),
            code="REQUIRED" if item["type"] == "missing" else item["type"].upper(),
            message=message(item),
        )
        for item in error.errors()
    ]
    malformed = any(item["type"] == "json_invalid" for item in error.errors())
    return JSONResponse(
        status_code=400 if malformed else 422,
        content=ErrorResponse(
            code="MALFORMED_INPUT" if malformed else "VALIDATION_ERROR",
            message="Malformed JSON body."
            if malformed
            else "Correct the invalid fields.",
            errors=fields,
        ).model_dump(exclude_none=True),
    )


async def http_error_handler(request: Request, error: HTTPException):
    codes = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 413: "PAYLOAD_TOO_LARGE"}
    response = await api_error_handler(
        request,
        ApiError(
            error.status_code,
            codes.get(error.status_code, "HTTP_ERROR"),
            str(error.detail),
        ),
    )
    if error.headers:
        response.headers.update(error.headers)
    return response
