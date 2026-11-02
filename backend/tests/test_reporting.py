from fastapi.testclient import TestClient
from test_finalization import new_draft, setup_billing


def test_invoice_history_and_summaries_use_independent_filters_and_currency_groups(
    profile_api,
):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        _, _, customer = setup_billing(client, headers)
        issued = []
        for index, currency in enumerate(("INR", "USD")):
            draft = new_draft(client, headers, customer, currency=currency)
            response = client.post(
                f"/api/v1/drafts/{draft['id']}/finalize",
                headers={**headers, "Idempotency-Key": f"issue-{index}"},
                json={"expected_revision": 1},
            )
            assert response.status_code == 201, response.text
            issued.append(response.json()["invoice"])
        client.post(
            f"/api/v1/invoices/{issued[0]['id']}/mark-paid",
            headers=headers,
            json={"paid_date": "2026-04-03"},
        )
        invoices = client.get(
            "/api/v1/invoices",
            headers=headers,
            params={"payment_status": "unpaid", "page_size": 1},
        ).json()
        assert invoices["total"] == 1
        assert invoices["items"][0]["currency"] == "USD"
        scope = {"from": "2026-04-01", "to": "2026-04-30"}
        summary = client.get("/api/v1/dashboard/summary", headers=headers, params=scope)
        assert summary.status_code == 200, summary.text
        assert summary.json()["invoice_count"] == 2
        assert summary.json()["clients_served"] == 1
        assert summary.json()["services_billed"] == 2
        buckets = {item["currency"]: item for item in summary.json()["currencies"]}
        assert buckets["INR"]["paid_amount"] == "1500.15"
        assert buckets["USD"]["unpaid_amount"] == "1500.15"
        history = client.get(
            f"/api/v1/clients/{customer['id']}/invoices", headers=headers
        ).json()
        assert history["total"] == 2
        detail = client.get(f"/api/v1/clients/{customer['id']}", headers=headers).json()
        assert detail["metrics"]["invoice_count"] == 2
        outside = client.get(
            "/api/v1/invoices/summary",
            headers=headers,
            params={"from": "2025-01-01", "to": "2025-01-31"},
        ).json()
        assert outside["invoice_count"] == 0
        assert client.get("/api/v1/invoices", headers=headers).json()["total"] == 2
