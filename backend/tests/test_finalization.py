from fastapi.testclient import TestClient


def setup_billing(client, headers):
    issuer = client.put(
        "/api/v1/issuer-profile",
        headers=headers,
        json={
            "display_name": "Example Consulting",
            "billing_address": {
                "line1": "12 Road",
                "city": "Delhi",
                "state": "Delhi",
                "postal_code": "110001",
                "country": "IN",
            },
            "payment_details": {"upi_id": "practice@bank"},
        },
    ).json()
    tax = client.put("/api/v1/tax-profile", headers=headers, json={}).json()
    customer = client.post(
        "/api/v1/clients",
        headers=headers,
        json={
            "display_name": "Acme",
            "billing_address": {"line1": "8 Road", "city": "Delhi", "country": "IN"},
        },
    ).json()
    return issuer, tax, customer


def new_draft(client, headers, customer, **extra):
    response = client.post(
        "/api/v1/drafts",
        headers=headers,
        json={
            "client_id": customer["id"],
            "issue_date": "2026-04-01",
            "line_items": [
                {
                    "description": "Consulting",
                    "billing_mode": "hours",
                    "quantity_value": "1.5",
                    "unit_rate": "1000.10",
                }
            ],
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_finalize_is_retry_safe_and_snapshots_survive_master_data_changes(profile_api):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        _, _, customer = setup_billing(client, headers)
        draft = new_draft(client, headers, customer)
        path = f"/api/v1/drafts/{draft['id']}/finalize"
        final_headers = {**headers, "Idempotency-Key": "first-invoice"}
        response = client.post(
            path, headers=final_headers, json={"expected_revision": 1}
        )
        assert response.status_code == 201, response.text
        invoice = response.json()["invoice"]
        assert invoice["invoice_number_display"] == "001"
        assert invoice["financial_year"] == "2026-27"
        assert invoice["grand_total"] == "1500.15"
        assert invoice["payment_status"] == "unpaid"
        retry = client.post(path, headers=final_headers, json={"expected_revision": 1})
        assert retry.status_code == 201
        assert retry.json() == response.json()
        conflict = client.post(
            path, headers=final_headers, json={"expected_revision": 2}
        )
        assert conflict.status_code == 409
        assert (
            client.patch(
                f"/api/v1/drafts/{draft['id']}",
                headers=headers,
                json={"expected_revision": 1, "notes": "late edit"},
            ).status_code
            == 409
        )
        client.patch(
            f"/api/v1/clients/{customer['id']}",
            headers=headers,
            json={"display_name": "Changed name"},
        )
        saved = client.get(f"/api/v1/invoices/{invoice['id']}", headers=headers)
        assert saved.status_code == 200
        assert saved.json()["client_snapshot"]["name"] == "Acme"
        assert (
            saved.json()["issuer_snapshot"]["payment_details"]["upi_id"]
            == "practice@bank"
        )
        assert (
            client.delete(
                f"/api/v1/clients/{customer['id']}", headers=headers
            ).status_code
            == 409
        )


def test_payment_state_and_historical_copy_are_independent_of_invoice_content(
    profile_api,
):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        _, _, customer = setup_billing(client, headers)
        draft = new_draft(client, headers, customer)
        invoice = client.post(
            f"/api/v1/drafts/{draft['id']}/finalize",
            headers={**headers, "Idempotency-Key": "issue"},
            json={"expected_revision": 1},
        ).json()["invoice"]
        path = f"/api/v1/invoices/{invoice['id']}"
        paid = client.post(
            path + "/mark-paid", headers=headers, json={"paid_date": "2026-04-05"}
        )
        assert paid.status_code == 200
        assert paid.json()["paid_date"] == "2026-04-05"
        assert client.get(path, headers=headers).json()["payment_status"] == "paid"
        assert (
            client.post(path + "/mark-unpaid", headers=headers).json()["paid_date"]
            is None
        )
        assert client.get(path, headers=headers).json() == invoice
        client.patch(
            f"/api/v1/clients/{customer['id']}",
            headers=headers,
            json={"display_name": "New master name"},
        )
        copy_headers = {**headers, "Idempotency-Key": "recurring-work"}
        copied = client.post(path + "/create-draft", headers=copy_headers)
        assert copied.status_code == 201, copied.text
        retried = client.post(path + "/create-draft", headers=copy_headers)
        assert retried.json() == copied.json()
        copy = client.get(
            f"/api/v1/drafts/{copied.json()['draft_id']}", headers=headers
        ).json()
        assert copy["id"] != draft["id"]
        assert copy["resolved_client"]["display_name"] == "Acme"
        assert copy["line_items"][0]["unit_rate"] == "1000.10"
        assert copy["revision"] == 1
