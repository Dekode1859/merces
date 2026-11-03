from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

PATH = "/api/v1/issuer-profile"


def billing_profile():
    return {
        "display_name": "Pratik Consulting",
        "legal_name": "Pratik Dwivedi",
        "entity_type": "individual",
        "billing_address": {
            "line1": "12 Example Road",
            "city": "Delhi",
            "state": "Delhi",
            "postal_code": "110001",
            "country": "IN",
        },
        "contact": {"email": "billing@example.com", "phone": "+919876543210"},
        "payment_details": {"upi_id": "pratik@example"},
        "default_template_id": "standard-v1",
    }


def test_billing_profile_requires_authentication():
    with TestClient(create_app(database_url="", supabase_url="")) as client:
        response = client.get("/api/v1/issuer-profile")

    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"
    assert response.headers["www-authenticate"] == "Bearer"


def test_new_account_can_explore_without_a_billing_profile(profile_api):
    application, token = profile_api
    with TestClient(application) as client:
        response = client.get(
            "/api/v1/issuer-profile", headers={"Authorization": f"Bearer {token()}"}
        )

    assert response.status_code == 404
    assert response.json()["code"] == "ISSUER_PROFILE_NOT_FOUND"


def test_saved_profile_survives_leaving_setup_and_restarting_the_api(
    profile_api, database_url, identity_provider
):
    application, token = profile_api
    subject = uuid4()
    headers = {"Authorization": f"Bearer {token(subject)}"}
    with TestClient(application) as client:
        saved = client.put(PATH, json=billing_profile(), headers=headers)
    assert saved.status_code == 200
    profile = saved.json()
    assert profile["display_name"] == "Pratik Consulting"
    assert profile["billing_address"]["postal_code"] == "110001"
    assert profile["payment_details"]["upi_id"] == "pratik@example"
    assert profile["account_id"] != str(subject)

    # No invoice is created; a new app instance must read the committed profile.
    restarted = create_app(database_url=database_url, supabase_url=identity_provider[0])
    with TestClient(restarted) as client:
        retrieved = client.get(PATH, headers=headers)
        replaced = client.put(
            PATH,
            json={"display_name": "New practice name"},
            headers=headers,
        )
    assert retrieved.status_code == 200
    assert retrieved.json() == profile
    assert replaced.status_code == 200
    assert replaced.json()["id"] == profile["id"]
    assert replaced.json()["created_at"] == profile["created_at"]
    assert replaced.json()["contact"]["email"] is None
    assert replaced.json()["billing_address"]["line1"] == ""


def test_partial_updates_replace_nested_objects_and_allow_explicit_clearing(
    profile_api,
):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        original = client.put(PATH, json=billing_profile(), headers=headers).json()
        response = client.patch(
            PATH,
            json={"contact": {"email": None}, "legal_name": None},
            headers=headers,
        )
        retrieved = client.get(PATH, headers=headers)

    assert response.status_code == 200
    updated = response.json()
    assert updated["contact"] == {"email": None, "phone": None}
    assert updated["legal_name"] is None
    assert updated["billing_address"] == original["billing_address"]
    assert updated["payment_details"] == original["payment_details"]
    assert updated["id"] == original["id"]
    assert updated["created_at"] == original["created_at"]
    assert updated["updated_at"] > original["updated_at"]
    assert retrieved.json() == updated


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"display_name": None}, "display_name"),
        ({"billing_address": None}, "billing_address"),
        ({"contact": {"email": "invalid-email"}}, "contact.email"),
        ({"billing_address": {"country": "India"}}, "billing_address.country"),
        ({"account_id": str(uuid4())}, "account_id"),
        ({"id": str(uuid4())}, "id"),
        ({"status": "active"}, "status"),
        ({"contact": {"private_note": "not a billing field"}}, "contact.private_note"),
    ],
)
def test_invalid_edits_return_field_errors_without_changing_saved_profile(
    profile_api, changes, field
):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        before = client.put(PATH, json=billing_profile(), headers=headers).json()
        response = client.patch(PATH, json=changes, headers=headers)
        after = client.get(PATH, headers=headers).json()

    assert response.status_code == 422
    error = response.json()
    assert error["code"] == "VALIDATION_ERROR"
    assert any(item["path"] == field for item in error["errors"])
    assert after == before


def test_accounts_cannot_read_or_update_each_others_billing_details(profile_api):
    application, token = profile_api
    alice = {"Authorization": f"Bearer {token()}"}
    bob = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        saved_alice = client.put(PATH, json=billing_profile(), headers=alice).json()
        assert client.get(PATH, headers=bob).status_code == 404
        assert (
            client.patch(
                PATH, json={"display_name": "Overwrite"}, headers=bob
            ).status_code
            == 404
        )
        saved_bob = client.put(PATH, json={"display_name": "Bob"}, headers=bob).json()
        # An account selector is never used to scope access.
        retrieved = client.get(
            PATH, params={"account_id": saved_bob["account_id"]}, headers=alice
        )

    assert saved_alice["account_id"] != saved_bob["account_id"]
    assert retrieved.json() == saved_alice


def test_database_outage_is_an_explicit_failure_not_a_fake_empty_profile(
    identity_provider,
):
    url, token = identity_provider
    application = create_app(
        database_url="postgresql://127.0.0.1:1/unavailable?connect_timeout=1",
        supabase_url=url,
    )
    with TestClient(application) as client:
        response = client.get(PATH, headers={"Authorization": f"Bearer {token()}"})
    assert response.status_code == 503
    assert response.json()["code"] == "DATABASE_UNAVAILABLE"


def test_incomplete_setup_can_be_saved_and_an_empty_patch_changes_nothing(profile_api):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        saved = client.put(PATH, json={"contact": {"email": ""}}, headers=headers)
        unchanged = client.patch(PATH, json={}, headers=headers)
    assert saved.status_code == 200
    assert saved.json()["display_name"] == ""
    assert saved.json()["contact"]["email"] is None
    assert unchanged.json() == saved.json()


def test_malformed_json_returns_a_structured_error_and_preserves_profile(profile_api):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}", "Content-Type": "application/json"}
    with TestClient(application) as client:
        before = client.put(PATH, json=billing_profile(), headers=headers).json()
        response = client.patch(PATH, content='{"contact":', headers=headers)
        after = client.get(PATH, headers=headers).json()
    assert response.status_code == 400
    assert response.json()["code"] == "MALFORMED_INPUT"
    assert after == before
