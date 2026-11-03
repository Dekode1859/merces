from datetime import datetime
from io import BytesIO
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.concurrency import run_in_threadpool
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel

from app.auth import current_account
from app.errors import ApiError, ErrorResponse

MAX_ASSET_SIZE = 5 * 1024 * 1024
AccountId = Annotated[UUID, Depends(current_account)]


class AssetMetadata(BaseModel):
    id: UUID
    purpose: Literal["logo", "signature"]
    content_type: Literal["image/png", "image/jpeg"]
    size: int
    width: int
    height: int
    created_at: datetime


def normalize_image(content_type, content):
    try:
        image = Image.open(BytesIO(content))
        expected = "PNG" if content_type == "image/png" else "JPEG"
        if image.format != expected:
            raise ValueError("Image content and Content-Type disagree")
        width, height = image.size
        if width > 4096 or height > 4096 or width * height > 16_000_000:
            raise ValueError("Image dimensions exceed the supported limit")
        image.load()
        image = image.convert("RGBA" if expected == "PNG" else "RGB")
        output = BytesIO()
        image.save(output, format=expected)
        content = output.getvalue()
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        Image.DecompressionBombError,
    ) as error:
        raise ApiError(
            422,
            "INVALID_IMAGE",
            "Upload a valid PNG or JPEG no larger than 4096 pixels on either side.",
        ) from error
    if len(content) > MAX_ASSET_SIZE:
        raise ApiError(413, "ASSET_TOO_LARGE", "Images must be at most 5 MiB.")
    return content, width, height


class AssetRepository:
    def __init__(self, database):
        self.database = database

    @staticmethod
    def validate_branding(connection, account, branding):
        for purpose in ("logo", "signature"):
            asset_id = branding.get(f"{purpose}_asset_id")
            if asset_id:
                row = connection.execute(
                    "SELECT id FROM invoicing.assets WHERE account_id = %s "
                    "AND id = %s AND purpose = %s FOR SHARE",
                    (account, asset_id, purpose),
                ).fetchone()
                if not row:
                    raise ApiError(
                        404,
                        "ASSET_NOT_FOUND",
                        "Branding asset was not found for this account and purpose.",
                    )

    def upload(self, account, purpose, content_type, content):
        content, width, height = normalize_image(content_type, content)
        with self.database.connect() as connection:
            return connection.execute(
                "INSERT INTO invoicing.assets (id, account_id, purpose, "
                "content_type, content, width, height) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id, purpose, "
                "content_type, "
                "octet_length(content) AS size, width, height, created_at",
                (uuid4(), account, purpose, content_type, content, width, height),
            ).fetchone()

    def get(self, account, asset_id):
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM invoicing.assets WHERE account_id = %s AND id = %s",
                (account, asset_id),
            ).fetchone()
            if row is None:
                raise ApiError(404, "ASSET_NOT_FOUND", "Asset was not found.")
            return row

    def delete(self, account, asset_id):
        with self.database.connect() as connection:
            asset = connection.execute(
                "SELECT id FROM invoicing.assets "
                "WHERE account_id = %s AND id = %s FOR UPDATE",
                (account, asset_id),
            ).fetchone()
            if asset is None:
                raise ApiError(404, "ASSET_NOT_FOUND", "Asset was not found.")
            used = connection.execute(
                "SELECT EXISTS(SELECT 1 FROM invoicing.issuer_profiles WHERE "
                "account_id = %s AND "
                "(data->'branding'->>'logo_asset_id' = %s OR "
                "data->'branding'->>'signature_asset_id' = %s)) "
                "OR EXISTS(SELECT 1 FROM invoicing.invoices WHERE account_id = %s AND "
                "(data->'issuer_snapshot'->'branding'->>'logo_asset_id' = %s OR "
                "data->'issuer_snapshot'->'branding'->>'signature_asset_id' = %s)) "
                "AS used",
                (
                    account,
                    str(asset_id),
                    str(asset_id),
                    account,
                    str(asset_id),
                    str(asset_id),
                ),
            ).fetchone()["used"]
            if used:
                raise ApiError(
                    409,
                    "ASSET_IN_USE",
                    "This asset is used by a billing profile or issued invoice.",
                )
            connection.execute(
                "DELETE FROM invoicing.assets WHERE account_id = %s AND id = %s",
                (account, asset_id),
            )


def asset_router(repository):
    router = APIRouter(
        prefix="/api/v1/assets",
        tags=["assets"],
        responses={
            code: {"model": ErrorResponse}
            for code in (400, 401, 404, 409, 413, 422, 503)
        },
    )

    @router.post(
        "",
        response_model=AssetMetadata,
        status_code=201,
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    media: {"schema": {"type": "string", "format": "binary"}}
                    for media in ("image/png", "image/jpeg")
                },
            }
        },
    )
    async def upload_asset(
        request: Request,
        account: AccountId,
        content_type: Annotated[Literal["image/png", "image/jpeg"], Header()],
        purpose: Literal["logo", "signature"] = "logo",
    ):
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_ASSET_SIZE:
                raise ApiError(413, "ASSET_TOO_LARGE", "Images must be at most 5 MiB.")
            data.extend(chunk)
        return await run_in_threadpool(
            repository.upload, account, purpose, content_type, bytes(data)
        )

    @router.get(
        "/{asset_id}",
        response_class=Response,
        responses={
            200: {
                "content": {
                    media: {"schema": {"type": "string", "format": "binary"}}
                    for media in ("image/png", "image/jpeg")
                }
            }
        },
    )
    def get_asset(asset_id: UUID, account: AccountId):
        asset = repository.get(account, asset_id)
        return Response(
            bytes(asset["content"]),
            media_type=asset["content_type"],
            headers={
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.delete("/{asset_id}", status_code=204)
    def delete_asset(asset_id: UUID, account: AccountId):
        repository.delete(account, asset_id)
        return Response(status_code=204)

    return router
