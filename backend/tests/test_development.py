from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient

from app.development.identity import ISSUER
from app.main import create_app
from app.runtime import Runtime


def test_local_workspace_needs_no_credentials_and_keeps_its_account(tmp_path):
    runtime = Runtime.environment(
        {
            "APP_MODE": "local",
            "LOCAL_DATABASE_PATH": str(tmp_path / "workspace.sqlite3"),
        }
    )
    origin = "http://127.0.0.1:5173"
    with TestClient(
        create_app(runtime=runtime), base_url=origin, client=("127.0.0.1", 50000)
    ) as client:
        owner = client.get("/api/v1/me").json()["id"]
        assert (
            client.patch(
                "/api/v1/me",
                json={"display_name": "Local owner"},
                headers={"Origin": origin},
            ).status_code
            == 200
        )
        assert client.get("/api/auth/session").status_code == 404
        assert (
            client.patch(
                "/api/v1/me",
                json={"display_name": "Other"},
                headers={"Origin": "http://localhost:8000"},
            ).status_code
            == 403
        )
        assert (
            client.get(
                "/api/v1/me", headers={"Sec-Fetch-Site": "cross-site"}
            ).status_code
            == 403
        )
        assert (
            client.get("/api/v1/me", headers={"Host": "example.test"}).status_code
            == 400
        )

    with TestClient(
        create_app(runtime=runtime), base_url=origin, client=("127.0.0.1", 50000)
    ) as client:
        account = client.get("/api/v1/me").json()
        assert account["id"] == owner
        assert account["display_name"] == "Local owner"

    with TestClient(
        create_app(runtime=runtime), base_url=origin, client=("192.0.2.1", 50000)
    ) as client:
        assert client.get("/api/v1/me").status_code == 403


@pytest.fixture
def local_runtime(tmp_path):
    return Runtime.environment(
        {
            "APP_MODE": "development",
            "DEV_DATABASE_PATH": str(tmp_path / "workspace.sqlite3"),
            "DEV_ACCOUNT_ID": str(uuid4()),
            "DEV_AUTH_SIGNING_KEY": "a" * 48,
        }
    )


def token(runtime, subject=None, **claims):
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "iss": ISSUER,
            "sub": str(subject or runtime.subject),
            "aud": "authenticated",
            "role": "authenticated",
            "iat": now,
            "exp": now + timedelta(minutes=5),
            **claims,
        },
        runtime.signing_key,
        algorithm="HS256",
    )


def headers(runtime, subject=None):
    return {"Authorization": f"Bearer {token(runtime, subject)}"}


def test_india_locations_are_local_authenticated_and_consistent(local_runtime):
    with TestClient(create_app(runtime=local_runtime)) as client:
        path = "/api/v1/locations/india"
        assert client.get(path).status_code == 401
        response = client.get(path, headers=headers(local_runtime))
        assert response.status_code == 200
        states = {state["name"]: state["cities"] for state in response.json()}
        assert len(states) == 36
        assert "Mumbai" in states["Maharashtra"]
        assert "Mumbai" not in states["Karnataka"]
        assert "Leh" in states["Ladakh"]
        assert "Puducherry" in states
        assert all(cities == sorted(set(cities)) for cities in states.values())
        assert (
            client.get(path, headers=headers(local_runtime)).json() == response.json()
        )


@pytest.mark.parametrize(
    "env,match",
    [
        ({}, "APP_MODE"),
        ({"APP_MODE": "invalid"}, "APP_MODE"),
        (
            {"APP_MODE": "local", "DATABASE_BACKEND": "supabase-rest"},
            "Local mode requires",
        ),
        ({"APP_MODE": "local", "AUTH_MODE": "oidc"}, "Local mode requires"),
        (
            {"APP_MODE": "local", "LOCAL_DATABASE_PATH": "relative.sqlite3"},
            "LOCAL_DATABASE_PATH",
        ),
        ({"APP_MODE": "development"}, "Local OIDC requires"),
        ({"APP_MODE": "production"}, "Production requires"),
        (
            {"APP_MODE": "production", "DEV_DATABASE_PATH": "anything"},
            "Production refuses",
        ),
        (
            {"APP_MODE": "production", "DEV_ACCOUNT_ID": "anything"},
            "Production refuses",
        ),
        (
            {"APP_MODE": "production", "DEV_AUTH_SIGNING_KEY": "anything"},
            "Production refuses",
        ),
        (
            {"APP_MODE": "development", "DATABASE_URL": "postgresql://production"},
            "Development refuses",
        ),
    ],
)
def test_runtime_never_falls_back(env, match):
    with pytest.raises(RuntimeError, match=match):
        Runtime.environment(env)


def test_unconfigured_entry_point_refuses_startup(monkeypatch):
    for name in list(__import__("os").environ):
        if name.startswith("DEV_") or name in (
            "APP_MODE",
            "DATABASE_URL",
            "SUPABASE_URL",
        ):
            monkeypatch.delenv(name)
    with pytest.raises(RuntimeError, match="APP_MODE"):
        with TestClient(create_app()):
            pass


def test_local_issuer_requires_service_auth_and_emits_verifiable_user_token(
    local_runtime,
):
    with TestClient(create_app(runtime=local_runtime)) as client:
        assert client.post("/internal/development/session").status_code == 401
        assert (
            client.post(
                "/internal/development/session",
                headers={"Authorization": "Bearer wrong"},
            ).status_code
            == 401
        )
        issued = client.post(
            "/internal/development/session",
            headers={"Authorization": f"Bearer {local_runtime.signing_key}"},
        )
        assert issued.status_code == 200
        assert issued.headers["cache-control"] == "no-store"
        access = issued.json()["access_token"]
        claims = jwt.decode(
            access,
            local_runtime.signing_key,
            algorithms=["HS256"],
            audience="authenticated",
            issuer=ISSUER,
        )
        assert claims["sub"] == local_runtime.subject
        assert claims["exp"] - claims["iat"] == 300
        assert (
            client.get(
                "/api/v1/me", headers={"Authorization": f"Bearer {access}"}
            ).status_code
            == 200
        )


def test_all_business_operations_still_require_signed_authentication(local_runtime):
    app = create_app(runtime=local_runtime)
    with TestClient(app) as client:
        for path, operations in app.openapi()["paths"].items():
            if not path.startswith("/api/v1/"):
                continue
            for method in operations:
                if method not in ("get", "post", "patch", "put", "delete"):
                    continue
                concrete = (
                    path.replace("{client_id}", str(uuid4()))
                    .replace("{draft_id}", str(uuid4()))
                    .replace("{invoice_id}", str(uuid4()))
                    .replace("{asset_id}", str(uuid4()))
                )
                response = client.request(method, concrete, json={})
                assert response.status_code == 401, (method, path, response.text)
        h = headers(local_runtime)
        for bad in (
            "garbage",
            token(local_runtime, exp=datetime.now(UTC) - timedelta(seconds=1)),
            token(local_runtime, aud="other"),
            token(local_runtime, role="service_role"),
            jwt.encode({"sub": local_runtime.subject}, "wrong" * 10, algorithm="HS256"),
        ):
            assert (
                client.get(
                    "/api/v1/me", headers={"Authorization": f"Bearer {bad}"}
                ).status_code
                == 401
            )
        assert client.get("/api/v1/me", headers=h).status_code == 200


def setup(client, h):
    profile = {
        "display_name": "Local studio",
        "billing_address": {
            "line1": "12 Road",
            "city": "Delhi",
            "state": "Delhi",
            "country": "IN",
        },
    }
    assert (
        client.put("/api/v1/issuer-profile", headers=h, json=profile).status_code == 200
    )
    assert client.put("/api/v1/tax-profile", headers=h, json={}).status_code == 200
    response = client.post(
        "/api/v1/clients", headers=h, json={**profile, "display_name": "Local client"}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.mark.parametrize("tax_setup", [None, {}, {"pan": "ABCDE1234F"}])
def test_non_gst_invoice_needs_no_gst_registration_or_tax_setup(
    local_runtime, tax_setup
):
    h = headers(local_runtime)
    party = {
        "display_name": "Independent professional",
        "billing_address": {"line1": "12 Road", "city": "Delhi", "country": "IN"},
    }
    with TestClient(create_app(runtime=local_runtime)) as client:
        assert (
            client.put("/api/v1/issuer-profile", headers=h, json=party).status_code
            == 200
        )
        if tax_setup is not None:
            assert (
                client.put("/api/v1/tax-profile", headers=h, json=tax_setup).status_code
                == 200
            )
        customer = client.post("/api/v1/clients", headers=h, json=party).json()
        draft = client.post(
            "/api/v1/drafts",
            headers=h,
            json={
                "client_id": customer["id"],
                "line_items": [
                    {
                        "description": "Consultation",
                        "quantity_value": "1",
                        "unit_rate": "1000",
                    }
                ],
            },
        ).json()
        response = client.post(
            f"/api/v1/drafts/{draft['id']}/finalize",
            headers={**h, "Idempotency-Key": str(uuid4())},
            json={"expected_revision": draft["revision"]},
        )
        assert response.status_code == 201, response.text
        invoice = response.json()["invoice"]
        assert invoice["tax"]["enabled"] is False
        assert invoice["tax_total"] == "0.00"
        assert invoice["grand_total"] == "1000.00"
        assert invoice["issuer_snapshot"]["tax_identifiers"] == {
            "pan": tax_setup.get("pan") if tax_setup else None,
            "gstin": None,
            "tax_registration_type": "unregistered",
        }
        assert (
            client.get(f"/api/v1/invoices/{invoice['id']}/pdf", headers=h).status_code
            == 200
        )
        rejected = client.post(
            "/api/v1/drafts",
            headers=h,
            json={
                "client_id": customer["id"],
                "tax": {"enabled": True, "rate": "18", "place_of_supply": "07"},
                "line_items": [
                    {
                        "description": "Consultation",
                        "quantity_value": "1",
                        "unit_rate": "1000",
                        "sac_code": "998311",
                    }
                ],
            },
        ).json()
        response = client.post(
            f"/api/v1/drafts/{rejected['id']}/finalize",
            headers={**h, "Idempotency-Key": str(uuid4())},
            json={"expected_revision": rejected["revision"]},
        )
        assert response.status_code == 422
        assert "tax_profile.gst.gstin" in {
            field["path"] for field in response.json()["errors"]
        }


@pytest.mark.parametrize(
    "scenario,expected_path",
    [
        ("valid", None),
        ("zero_rate", None),
        ("no_client", "client_id"),
        ("no_date", "issue_date"),
        ("no_lines", "line_items"),
        ("no_description", "line_items.0.description"),
        ("zero_quantity", "line_items.0.quantity_value"),
        ("no_rate", "line_items.0.unit_rate"),
        ("early_due_date", "due_date"),
        ("client_address", "client.billing_address.city"),
        ("gst", "tax_profile.gst.gstin"),
        ("reverse_charge", "tax.reverse_charge"),
    ],
)
def test_review_readiness_matches_authoritative_finalization(
    local_runtime, scenario, expected_path
):
    h = headers(local_runtime)
    with TestClient(create_app(runtime=local_runtime)) as client:
        customer = setup(client, h)
        line = {
            "description": "Consultation",
            "quantity_value": "1",
            "unit_rate": "100",
        }
        body = {"client_id": customer, "issue_date": "2026-11-05", "line_items": [line]}
        if scenario == "no_client":
            body["client_id"] = None
        elif scenario == "no_date":
            body["issue_date"] = None
        elif scenario == "no_lines":
            body["line_items"] = []
        elif scenario == "no_description":
            line["description"] = ""
        elif scenario == "zero_quantity":
            line["quantity_value"] = "0"
        elif scenario == "no_rate":
            line["unit_rate"] = None
        elif scenario == "zero_rate":
            line["unit_rate"] = "0"
        elif scenario == "early_due_date":
            body["due_date"] = "2026-11-04"
        elif scenario == "client_address":
            assert (
                client.patch(
                    f"/api/v1/clients/{customer}",
                    headers=h,
                    json={"billing_address": {}},
                ).status_code
                == 200
            )
        elif scenario == "gst":
            body["tax"] = {"enabled": True}
        elif scenario == "reverse_charge":
            body["tax"] = {"enabled": False, "reverse_charge": True}
        draft = client.post("/api/v1/drafts", headers=h, json=body).json()
        errors = draft["finalization_errors"]
        assert client.get("/api/v1/invoices", headers=h).json()["total"] == 0
        assert (
            client.get(f"/api/v1/drafts/{draft['id']}", headers=h).json()[
                "finalization_errors"
            ]
            == errors
        )
        response = client.post(
            f"/api/v1/drafts/{draft['id']}/finalize",
            headers={**h, "Idempotency-Key": str(uuid4())},
            json={"expected_revision": draft["revision"]},
        )
        if expected_path:
            assert expected_path in {error["path"] for error in errors}
            assert response.status_code == 422
            assert response.json()["errors"] == errors
        else:
            assert errors == []
            assert response.status_code == 201, response.text


def test_persistent_full_workflow_and_two_account_isolation(local_runtime):
    h = headers(local_runtime)
    other = headers(local_runtime, uuid4())
    with TestClient(create_app(runtime=local_runtime)) as client:
        client_id = setup(client, h)
        draft = client.post(
            "/api/v1/drafts",
            headers=h,
            json={
                "client_id": client_id,
                "line_items": [
                    {
                        "description": "Hourly service",
                        "billing_mode": "hours",
                        "quantity_value": "1.25",
                        "unit_rate": "123.4567",
                    }
                ],
            },
        ).json()
        draft_id = draft["id"]
        for path in (
            "/api/v1/issuer-profile",
            f"/api/v1/clients/{client_id}",
            f"/api/v1/drafts/{draft_id}",
        ):
            assert client.get(path, headers=other).status_code == 404
        assert client.get("/api/v1/clients", headers=other).json()["total"] == 0
        assert (
            client.patch(
                f"/api/v1/drafts/{draft_id}",
                headers=other,
                json={"expected_revision": 1, "notes": "intrusion"},
            ).status_code
            == 404
        )
        assert (
            client.delete(f"/api/v1/clients/{client_id}", headers=other).status_code
            == 404
        )
        saved = client.patch(
            f"/api/v1/drafts/{draft_id}",
            headers=h,
            json={"expected_revision": 1, "notes": "Persist me"},
        ).json()
        assert saved["revision"] == 2
        assert (
            client.patch(
                f"/api/v1/drafts/{draft_id}",
                headers=h,
                json={"expected_revision": 1, "notes": "stale"},
            ).status_code
            == 409
        )
    # Restart with identical configuration, without external services.
    with TestClient(create_app(runtime=local_runtime)) as client:
        assert (
            client.get(f"/api/v1/drafts/{draft_id}", headers=h).json()["notes"]
            == "Persist me"
        )
        command = {**h, "Idempotency-Key": str(uuid4())}
        issued = client.post(
            f"/api/v1/drafts/{draft_id}/finalize",
            headers=command,
            json={"expected_revision": 2},
        )
        assert issued.status_code == 201, issued.text
        invoice = issued.json()["invoice"]
        invoice_id = invoice["id"]
        assert invoice["grand_total"] == "154.32"
        assert (
            client.post(
                f"/api/v1/drafts/{draft_id}/finalize",
                headers=command,
                json={"expected_revision": 2},
            ).json()
            == issued.json()
        )
        assert client.get("/api/v1/invoices", headers=h).json()["total"] == 1
        assert client.get("/api/v1/invoices", headers=other).json()["total"] == 0
        for suffix in ("", "/pdf"):
            assert (
                client.get(
                    f"/api/v1/invoices/{invoice_id}{suffix}", headers=other
                ).status_code
                == 404
            )
        assert (
            client.post(
                f"/api/v1/invoices/{invoice_id}/mark-paid",
                headers=other,
                json={"paid_date": "2026-11-03"},
            ).status_code
            == 404
        )
        assert client.get(
            f"/api/v1/invoices/{invoice_id}/pdf", headers=h
        ).content.startswith(b"%PDF")
        assert (
            client.post(
                f"/api/v1/invoices/{invoice_id}/mark-paid",
                headers=h,
                json={"paid_date": "2026-11-03"},
            ).json()["payment_status"]
            == "paid"
        )
        assert (
            client.delete(f"/api/v1/clients/{client_id}", headers=h).status_code == 409
        )
        assert (
            client.post(f"/api/v1/clients/{client_id}/archive", headers=h).status_code
            == 200
        )
        assert (
            client.post(f"/api/v1/clients/{client_id}/restore", headers=h).status_code
            == 200
        )
        copy = client.post(
            f"/api/v1/invoices/{invoice_id}/create-draft",
            headers={**h, "Idempotency-Key": str(uuid4())},
        )
        assert copy.status_code == 201, copy.text
        assert (
            client.delete(
                f"/api/v1/drafts/{copy.json()['draft_id']}", headers=h
            ).status_code
            == 204
        )
        assert (
            client.get("/api/v1/dashboard/summary", headers=h).json()["invoice_count"]
            == 1
        )
        assert (
            client.patch(
                f"/api/v1/drafts/{draft_id}",
                headers=h,
                json={"expected_revision": 2, "notes": "retired"},
            ).status_code
            == 409
        )


def test_transaction_failure_leaves_no_invoice_number_or_partial_write(
    local_runtime, monkeypatch
):
    from app.development.storage import LocalTransaction

    h = headers(local_runtime)
    with TestClient(create_app(runtime=local_runtime)) as client:
        client_id = setup(client, h)
        draft = client.post(
            "/api/v1/drafts",
            headers=h,
            json={
                "client_id": client_id,
                "line_items": [
                    {"description": "Service", "quantity_value": "1", "unit_rate": "10"}
                ],
            },
        ).json()
        original = LocalTransaction.issue

        def fail_after_issue(self, *args):
            original(self, *args)
            raise RuntimeError("storage failure")

        with monkeypatch.context() as patch:
            patch.setattr(LocalTransaction, "issue", fail_after_issue)
            with pytest.raises(RuntimeError, match="storage failure"):
                client.post(
                    f"/api/v1/drafts/{draft['id']}/finalize",
                    headers={**h, "Idempotency-Key": "rollback"},
                    json={"expected_revision": 1},
                )
        response = client.post(
            f"/api/v1/drafts/{draft['id']}/finalize",
            headers={**h, "Idempotency-Key": "rollback"},
            json={"expected_revision": 1},
        )
        assert response.status_code == 201, response.text
        assert response.json()["invoice"]["invoice_number_display"] == "001"


@pytest.mark.parametrize(
    "changes",
    [
        {"DEV_DATABASE_PATH": "relative.sqlite3"},
        {"DEV_DATABASE_PATH": "https://example.com/database"},
        {"DEV_ACCOUNT_ID": "not-a-uuid"},
        {"DEV_AUTH_SIGNING_KEY": "short"},
    ],
)
def test_incomplete_or_unsafe_development_configuration_is_rejected(
    local_runtime, changes
):
    env = {
        "APP_MODE": "development",
        "DEV_DATABASE_PATH": str(local_runtime.local_path),
        "DEV_ACCOUNT_ID": local_runtime.subject,
        "DEV_AUTH_SIGNING_KEY": local_runtime.signing_key,
        **changes,
    }
    with pytest.raises(RuntimeError):
        Runtime.environment(env)
    assert not local_runtime.local_path.exists()


def test_production_has_no_local_issuer_or_storage(tmp_path):
    local = tmp_path / "should-not-exist.sqlite3"
    with pytest.raises(RuntimeError, match="Production refuses"):
        Runtime.environment(
            {
                "APP_MODE": "production",
                "DATABASE_URL": "postgresql://prod",
                "SUPABASE_URL": "https://prod.example",
                "DEV_DATABASE_PATH": str(local),
            }
        )
    assert not local.exists()
    with TestClient(create_app(database_url="", supabase_url="")) as client:
        assert client.post("/internal/development/session").status_code == 404
        assert client.get("/api/v1/me").status_code == 401


def test_production_verifier_does_not_accept_development_tokens(
    local_runtime, identity_provider
):
    url, _ = identity_provider
    with TestClient(create_app(database_url="", supabase_url=url)) as client:
        assert (
            client.get("/api/v1/me", headers=headers(local_runtime)).status_code == 401
        )
