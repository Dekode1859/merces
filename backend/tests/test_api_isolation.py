from fastapi.testclient import TestClient
from test_finalization import new_draft, setup_billing


def test_all_documented_business_operations_require_authentication(profile_api):
    application, _ = profile_api
    with TestClient(application) as client:
        spec = client.get("/openapi.json").json()
        for path, operations in spec["paths"].items():
            if not path.startswith("/api/v1/"):
                continue
            for variable in ("client_id", "draft_id", "invoice_id", "asset_id"):
                path = path.replace(
                    "{" + variable + "}", "11111111-1111-4111-8111-111111111111"
                )
            for method, operation in operations.items():
                assert operation["security"] == [{"HTTPBearer": []}]
                response = client.request(method.upper(), path, json={})
                assert response.status_code == 401, (method, path, response.text)


def test_other_accounts_cannot_access_or_reference_owned_records(profile_api):
    application, token = profile_api
    owner = {"Authorization": f"Bearer {token()}"}
    other = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        _, _, customer = setup_billing(client, owner)
        issued = new_draft(client, owner, customer)
        draft = new_draft(client, owner, customer)
        invoice = client.post(
            f"/api/v1/drafts/{issued['id']}/finalize",
            headers={**owner, "Idempotency-Key": "owner-issue"},
            json={"expected_revision": 1},
        ).json()["invoice"]
        client_path = f"/clients/{customer['id']}"
        draft_path = f"/drafts/{draft['id']}"
        invoice_path = f"/invoices/{invoice['id']}"
        targets = [
            ("GET", client_path, None),
            ("PATCH", client_path, {"display_name": "stolen"}),
            ("DELETE", client_path, None),
            ("POST", client_path + "/archive", None),
            ("POST", client_path + "/restore", None),
            ("GET", client_path + "/invoices", None),
            ("GET", draft_path, None),
            ("DELETE", draft_path, None),
            ("PATCH", draft_path, {"expected_revision": 1, "notes": "stolen"}),
            ("POST", draft_path + "/finalize", {"expected_revision": 1}),
            ("GET", invoice_path, None),
            ("GET", invoice_path + "/pdf", None),
            ("POST", invoice_path + "/mark-paid", {"paid_date": "2026-04-03"}),
            ("POST", invoice_path + "/mark-unpaid", None),
            ("POST", invoice_path + "/create-draft", None),
        ]
        for method, path, body in targets:
            response = client.request(
                method,
                "/api/v1" + path,
                json=body,
                headers={**other, "Idempotency-Key": "attack"},
            )
            assert response.status_code == 404, (method, path, response.text)
        assert (
            client.post(
                "/api/v1/drafts", headers=other, json={"client_id": customer["id"]}
            ).status_code
            == 404
        )
        assert client.get("/api/v1/invoices", headers=other).json()["total"] == 0
        assert client.get("/api/v1/drafts", headers=other).json()["total"] == 0
        assert client.get("/api/v1" + invoice_path, headers=owner).json() == invoice
        assert client.get("/api/v1" + draft_path, headers=owner).json() == draft
