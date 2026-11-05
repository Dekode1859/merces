from dataclasses import replace

from fastapi.testclient import TestClient


def test_login_fills_an_existing_blank_name_without_replacing_a_chosen_name(
    profile_api,
):
    application, token = profile_api
    bearer = token(email="owner@example.com")
    headers = {"Authorization": f"Bearer {bearer}"}
    identity = application.state.identity_verifier.verify(bearer)
    with TestClient(application) as client:
        initial = client.get("/api/v1/me", headers=headers).json()
        assert initial["display_name"] == ""
        named = replace(identity, display_name="Provider name")
        assert str(application.state.accounts.resolve_account(named)) == initial["id"]
        assert (
            client.get("/api/v1/me", headers=headers).json()["display_name"]
            == "Provider name"
        )
        assert (
            client.patch(
                "/api/v1/me", headers=headers, json={"display_name": "Chosen name"}
            ).status_code
            == 200
        )
        application.state.accounts.resolve_account(
            replace(named, display_name="Changed upstream")
        )
        assert (
            client.get("/api/v1/me", headers=headers).json()["display_name"]
            == "Chosen name"
        )


def test_account_and_settings_are_provisioned_once_and_can_be_updated(profile_api):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token(email='owner@example.com')}"}
    with TestClient(application) as client:
        me = client.get("/api/v1/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["email"] == "owner@example.com"
        settings = client.get("/api/v1/settings", headers=headers)
        assert settings.status_code == 200
        assert settings.json()["id"] == me.json()["settings_profile_id"]
        assert "currency" not in settings.json()
        updated = client.patch(
            "/api/v1/me", json={"display_name": "My practice"}, headers=headers
        )
        assert updated.status_code == 200
        assert updated.json()["display_name"] == "My practice"
        preferences = client.patch(
            "/api/v1/settings",
            json={"ui_preferences": {"theme": "dark"}},
            headers=headers,
        )
        assert preferences.status_code == 200
        reread = client.get("/api/v1/settings", headers=headers).json()
        assert reread["id"] == settings.json()["id"]
        assert reread["ui_preferences"] == {"theme": "dark"}
        assert reread["ui_preferences"] == {"theme": "dark"}


def test_tax_profile_requires_issuer_and_validates_registered_identifiers(profile_api):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        assert (
            client.put("/api/v1/tax-profile", json={}, headers=headers).status_code
            == 404
        )
        issuer = client.put(
            "/api/v1/issuer-profile",
            json={"display_name": "Consultant"},
            headers=headers,
        ).json()
        invalid = client.put(
            "/api/v1/tax-profile",
            json={
                "tax_registration_type": "gst_registered",
                "gst": {"registered": True},
            },
            headers=headers,
        )
        assert invalid.status_code == 422
        assert invalid.json()["errors"][0]["path"] == "gst.gstin"
        saved = client.put(
            "/api/v1/tax-profile",
            json={
                "tax_registration_type": "gst_registered",
                "gst": {
                    "registered": True,
                    "gstin": "07ABCDE1234F1Z5",
                    "default_tax_rate": "18",
                },
            },
            headers=headers,
        )
        assert saved.status_code == 200
        assert saved.json()["issuer_profile_id"] == issuer["id"]
        profile = client.get("/api/v1/issuer-profile", headers=headers).json()
        assert profile["tax_profile_id"] == saved.json()["id"]
        cleared = client.patch(
            "/api/v1/tax-profile",
            json={
                "tax_registration_type": "unregistered",
                "gst": {"registered": False},
            },
            headers=headers,
        )
        assert cleared.status_code == 200
        assert cleared.json()["gst"]["gstin"] is None
