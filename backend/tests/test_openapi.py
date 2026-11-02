from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

PATH = "/api/v1/issuer-profile"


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
            "urn:invoice-api",
            Resource.from_contents(spec, default_specification=DRAFT202012),
        )
        schema = {"$ref": "urn:invoice-api#/components/schemas/IssuerProfile"}
        Draft202012Validator(
            schema, registry=registry, format_checker=FormatChecker()
        ).validate(saved.json())

        invalid = client.patch(
            PATH, json={"account_id": "caller-owned"}, headers=headers
        )
        assert invalid.status_code == 422
        error_schema = {"$ref": "urn:invoice-api#/components/schemas/ErrorResponse"}
        Draft202012Validator(error_schema, registry=registry).validate(invalid.json())
        documented_error = operations["patch"]["responses"]["422"]
        assert documented_error["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/ErrorResponse"
        }
