import json
from pathlib import Path

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from app.main import create_app
from app.runtime import Runtime

PATH = "/api/v1/issuer-profile"


def test_local_contract_matches_running_api(tmp_path):
    runtime = Runtime.environment(
        {
            "APP_MODE": "local",
            "LOCAL_DATABASE_PATH": str(tmp_path / "workspace.sqlite3"),
        }
    )
    with TestClient(
        create_app(runtime=runtime),
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
    ) as client:
        response = client.get("/openapi.json")
        assert response.status_code == 200
        assert response.json() == json.loads(
            (Path(__file__).resolve().parents[1] / "openapi.local.json").read_text(
                encoding="utf-8"
            )
        )
        schema = response.json()
        assert "securitySchemes" not in schema["components"]
        assert "/api/auth/session" not in schema["paths"]
        operation = schema["paths"]["/api/v1/me"]["patch"]
        assert "security" not in operation
        assert "401" not in operation["responses"]
        assert "403" in operation["responses"]
        assert (
            client.patch("/api/v1/me", json={"display_name": "Local"}).status_code
            == 200
        )


def test_documented_profile_example_runs_and_responses_match_the_public_schema(
    profile_api,
):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        spec_response = client.get("/openapi.json")
        assert spec_response.status_code == 200
        spec = spec_response.json()
        operations = spec["paths"][PATH]
        assert set(operations) == {"get", "put", "patch"}
        for method in ("get", "put", "patch"):
            assert operations[method]["security"] == [{"HTTPBearer": []}]

        example = spec["components"]["schemas"]["IssuerInput"]["examples"][0]
        saved = client.put(PATH, json=example, headers=headers)
        assert saved.status_code == 200
        registry = Registry().with_resource(
            "urn:merces-api",
            Resource.from_contents(spec, default_specification=DRAFT202012),
        )
        schema = {"$ref": "urn:merces-api#/components/schemas/IssuerProfile"}
        Draft202012Validator(
            schema, registry=registry, format_checker=FormatChecker()
        ).validate(saved.json())

        invalid = client.patch(
            PATH, json={"account_id": "caller-owned"}, headers=headers
        )
        assert invalid.status_code == 422
        error_schema = {"$ref": "urn:merces-api#/components/schemas/ErrorResponse"}
        Draft202012Validator(error_schema, registry=registry).validate(invalid.json())
        documented_error = operations["patch"]["responses"]["422"]
        assert documented_error["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/ErrorResponse"
        }
