from fastapi.testclient import TestClient

from app.main import create_app


def test_api_liveness():
    with TestClient(create_app(database_url="", supabase_url="")) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
