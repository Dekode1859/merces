import pytest
from fastapi.testclient import TestClient

from app.main import create_app


def test_cors_allows_frontend_writes_and_idempotency_header(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", "http://localhost:5173")
    with TestClient(create_app(database_url="", supabase_url="")) as client:
        response = client.options(
            "/api/v1/drafts",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": (
                    "authorization,content-type,idempotency-key"
                ),
            },
        )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_create_client_contract_requires_a_name(profile_api):
    application, _ = profile_api
    with TestClient(application) as client:
        spec = client.get("/openapi.json").json()
    assert "display_name" in spec["components"]["schemas"]["ClientInput"]["required"]


@pytest.mark.parametrize("value", ["2026-04-01T00:00:00", 0])
def test_invoice_dates_accept_calendar_dates_not_timestamps(profile_api, value):
    application, token = profile_api
    with TestClient(application) as client:
        response = client.post(
            "/api/v1/drafts",
            json={"issue_date": value},
            headers={"Authorization": f"Bearer {token()}"},
        )
    assert response.status_code == 422


def test_framework_errors_use_the_same_error_contract():
    with TestClient(create_app(database_url="", supabase_url="")) as client:
        response = client.get("/api/v1/unknown-resource")
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"
