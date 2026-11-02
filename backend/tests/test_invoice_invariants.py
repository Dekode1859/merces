from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from test_finalization import new_draft, setup_billing


def test_failed_finalization_leaves_the_draft_and_does_not_consume_a_number(
    profile_api,
):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        _, _, customer = setup_billing(client, headers)
        draft = new_draft(client, headers, customer, line_items=[])
        path = f"/api/v1/drafts/{draft['id']}"
        failed = client.post(
            path + "/finalize",
            headers={**headers, "Idempotency-Key": "retry-after-correction"},
            json={"expected_revision": 1},
        )
        assert failed.status_code == 422
        assert any(error["path"] == "line_items" for error in failed.json()["errors"])
        assert client.get(path, headers=headers).json()["revision"] == 1
        saved = client.patch(
            path,
            headers=headers,
            json={
                "expected_revision": 1,
                "line_items": [
                    {"description": "Fixed", "quantity_value": "1", "unit_rate": "100"}
                ],
            },
        ).json()
        issued = client.post(
            path + "/finalize",
            headers={**headers, "Idempotency-Key": "retry-after-correction"},
            json={"expected_revision": saved["revision"]},
        )
        assert issued.status_code == 201
        assert issued.json()["invoice"]["invoice_number_display"] == "001"


def test_concurrent_finalizations_allocate_unique_numbers_and_same_key_replays(
    profile_api,
):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        _, _, customer = setup_billing(client, headers)
        drafts = [new_draft(client, headers, customer) for _ in range(4)]

    def issue(index):
        with TestClient(application) as client:
            return client.post(
                f"/api/v1/drafts/{drafts[index]['id']}/finalize",
                headers={**headers, "Idempotency-Key": f"parallel-{index}"},
                json={"expected_revision": 1},
            )

    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(issue, range(4)))
    assert all(response.status_code == 201 for response in responses), [
        response.text for response in responses
    ]
    assert sorted(
        response.json()["invoice"]["invoice_number"] for response in responses
    ) == [1, 2, 3, 4]
    with ThreadPoolExecutor(max_workers=4) as pool:
        retries = list(pool.map(issue, [0, 0, 0, 0]))
    assert all(response.json() == responses[0].json() for response in retries)


def test_domestic_gst_components_and_reverse_charge_are_calculated_authoritatively(
    profile_api,
):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        _, _, customer = setup_billing(client, headers)
        registered = client.put(
            "/api/v1/tax-profile",
            headers=headers,
            json={
                "tax_registration_type": "gst_registered",
                "gst": {
                    "registered": True,
                    "gstin": "07ABCDE1234F1Z5",
                    "default_tax_rate": "18",
                },
            },
        )
        assert registered.status_code == 200
        for index, (state, reverse, components, total) in enumerate(
            [
                (
                    "07",
                    False,
                    {"cgst": "9.00", "sgst": "9.00", "igst": "0.00"},
                    "118.00",
                ),
                (
                    "27",
                    False,
                    {"cgst": "0.00", "sgst": "0.00", "igst": "18.00"},
                    "118.00",
                ),
                (
                    "07",
                    True,
                    {"cgst": "9.00", "sgst": "9.00", "igst": "0.00"},
                    "100.00",
                ),
            ]
        ):
            draft = new_draft(
                client,
                headers,
                customer,
                tax={
                    "enabled": True,
                    "rate": "18",
                    "reverse_charge": reverse,
                    "place_of_supply": state,
                },
                line_items=[
                    {
                        "description": "Consultation",
                        "quantity_value": "1",
                        "unit_rate": "100",
                        "sac_code": "998311",
                    }
                ],
            )
            response = client.post(
                f"/api/v1/drafts/{draft['id']}/finalize",
                headers={**headers, "Idempotency-Key": f"gst-{index}"},
                json={"expected_revision": 1},
            )
            assert response.status_code == 201, response.text
            assert response.json()["invoice"]["tax_components"] == components
            assert response.json()["invoice"]["grand_total"] == total


def test_storage_failure_rolls_back_invoice_number_idempotency_and_draft_retirement(
    profile_api, fail_invoice_storage
):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        _, _, customer = setup_billing(client, headers)
        draft = new_draft(client, headers, customer)
        path = f"/api/v1/drafts/{draft['id']}"
        command = {**headers, "Idempotency-Key": "storage-retry"}
        with fail_invoice_storage():
            failed = client.post(
                path + "/finalize", headers=command, json={"expected_revision": 1}
            )
            assert failed.status_code == 503
            assert client.get(path, headers=headers).json() == draft
            assert client.get("/api/v1/invoices", headers=headers).json()["total"] == 0
        retry = client.post(
            path + "/finalize", headers=command, json={"expected_revision": 1}
        )
        assert retry.status_code == 201, retry.text
        assert retry.json()["invoice"]["invoice_number"] == 1


def test_numbering_is_scoped_to_indian_financial_year(profile_api):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        _, _, customer = setup_billing(client, headers)
        for index, (issued, year, number) in enumerate(
            [
                ("2026-03-31", "2025-26", 1),
                ("2026-04-01", "2026-27", 1),
                ("2026-04-02", "2026-27", 2),
            ]
        ):
            draft = new_draft(client, headers, customer, issue_date=issued)
            result = client.post(
                f"/api/v1/drafts/{draft['id']}/finalize",
                headers={**headers, "Idempotency-Key": f"year-{index}"},
                json={"expected_revision": 1},
            ).json()["invoice"]
            assert result["financial_year"] == year
            assert result["invoice_number"] == number
