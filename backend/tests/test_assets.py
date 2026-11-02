from io import BytesIO

from fastapi.testclient import TestClient
from PIL import Image


def test_branding_assets_are_owned_and_cannot_be_deleted_while_in_use(profile_api):
    application, token = profile_api
    owner = {"Authorization": f"Bearer {token()}"}
    other = {"Authorization": f"Bearer {token()}"}
    buffer = BytesIO()
    Image.new("RGB", (120, 40), "navy").save(buffer, "PNG")
    with TestClient(application) as client:
        uploaded = client.post(
            "/api/v1/assets?purpose=logo",
            headers={**owner, "Content-Type": "image/png"},
            content=buffer.getvalue(),
        )
        assert uploaded.status_code == 201, uploaded.text
        asset_id = uploaded.json()["id"]
        assert (
            client.get(f"/api/v1/assets/{asset_id}", headers=other).status_code == 404
        )
        stolen = client.put(
            "/api/v1/issuer-profile",
            headers=other,
            json={"branding": {"logo_asset_id": asset_id}},
        )
        assert stolen.status_code == 404
        saved = client.put(
            "/api/v1/issuer-profile",
            headers=owner,
            json={"branding": {"logo_asset_id": asset_id}},
        )
        assert saved.status_code == 200
        assert (
            client.delete(f"/api/v1/assets/{asset_id}", headers=owner).status_code
            == 409
        )
        assert (
            client.get(f"/api/v1/assets/{asset_id}", headers=owner).headers[
                "content-type"
            ]
            == "image/png"
        )
        client.patch(
            "/api/v1/issuer-profile",
            headers=owner,
            json={"branding": {"logo_asset_id": None}},
        )
        assert (
            client.delete(f"/api/v1/assets/{asset_id}", headers=owner).status_code
            == 204
        )
        invalid = client.post(
            "/api/v1/assets?purpose=logo",
            headers={**owner, "Content-Type": "image/png"},
            content=b"not an image",
        )
        assert invalid.status_code == 422
