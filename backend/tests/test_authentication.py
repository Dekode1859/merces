from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

PATH = "/api/v1/issuer-profile"


@pytest.mark.parametrize(
    "claims",
    [
        {"exp": datetime.now(UTC) - timedelta(minutes=1)},
        {"aud": "another-app"},
        {"iss": "https://another-provider.example/auth/v1"},
        {"role": "service_role"},
        {"sub": "not-a-user-uuid"},
    ],
)
def test_invalid_user_tokens_never_reach_profile_storage(identity_provider, claims):
    url, token = identity_provider
    # No database is configured: if token validation were bypassed, this returns 503.
    application = create_app(database_url="", supabase_url=url)
    with TestClient(application) as client:
        response = client.get(
            PATH, headers={"Authorization": f"Bearer {token(**claims)}"}
        )
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"


def test_tampered_signature_cannot_authenticate(identity_provider):
    url, token = identity_provider
    parts = token().split(".")
    parts[2] = ("A" if parts[2][0] != "A" else "B") + parts[2][1:]
    application = create_app(database_url="", supabase_url=url)
    with TestClient(application) as client:
        response = client.get(
            PATH, headers={"Authorization": f"Bearer {'.'.join(parts)}"}
        )
    assert response.status_code == 401


def test_identity_provider_outage_is_distinct_from_invalid_credentials(
    identity_provider,
):
    _, token = identity_provider
    application = create_app(database_url="", supabase_url="http://127.0.0.1:1")
    with TestClient(application) as client:
        response = client.get(PATH, headers={"Authorization": f"Bearer {token()}"})
    assert response.status_code == 503
    assert response.json()["code"] == "AUTH_UNAVAILABLE"
