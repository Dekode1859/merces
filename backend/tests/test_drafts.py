from fastapi.testclient import TestClient


def test_draft_autosave_calculates_decimals_and_rejects_stale_edits(profile_api):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        created = client.post("/api/v1/drafts", json={}, headers=headers)
        assert created.status_code == 201
        draft = created.json()
        assert draft["client_id"] is None
        assert draft["grand_total"] == "0.00"
        path = f"/api/v1/drafts/{draft['id']}"
        saved = client.patch(
            path,
            headers=headers,
            json={
                "expected_revision": draft["revision"],
                "line_items": [
                    {
                        "description": "Consultation",
                        "billing_mode": "hours",
                        "quantity_value": "1.5",
                        "unit_rate": "1000.10",
                    },
                    {
                        "description": "Research",
                        "quantity_value": "3",
                        "unit_rate": "0.335",
                    },
                ],
            },
        )
        assert saved.status_code == 200
        assert saved.json()["subtotal"] == "1501.16"
        assert saved.json()["line_items"][1]["line_total"] == "1.01"
        stale = client.patch(
            path, headers=headers, json={"expected_revision": 1, "notes": "stale"}
        )
        assert stale.status_code == 409
        assert stale.json()["code"] == "STALE_DRAFT_REVISION"
        assert client.get(path, headers=headers).json() == saved.json()
        assert client.delete(path, headers=headers).status_code == 204
        assert client.get(path, headers=headers).status_code == 404


def test_draft_resolves_live_client_fields_but_preserves_sparse_overrides(profile_api):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        saved_client = client.post(
            "/api/v1/clients",
            headers=headers,
            json={
                "display_name": "Acme",
                "billing_address": {"city": "Delhi"},
                "contact": {"email": "billing@acme.example"},
            },
        ).json()
        draft = client.post(
            "/api/v1/drafts",
            headers=headers,
            json={
                "client_id": saved_client["id"],
                "overrides": {"client.contact.email": "alternate@acme.example"},
                "line_items": [
                    {"description": "Work", "quantity_value": "1", "unit_rate": "100"}
                ],
            },
        ).json()
        client.patch(
            f"/api/v1/clients/{saved_client['id']}",
            headers=headers,
            json={
                "billing_address": {"city": "Mumbai"},
                "contact": {"email": "changed@acme.example"},
            },
        )
        refreshed = client.get(f"/api/v1/drafts/{draft['id']}", headers=headers).json()
        assert refreshed["resolved_client"]["billing_address"]["city"] == "Mumbai"
        assert (
            refreshed["resolved_client"]["contact"]["email"] == "alternate@acme.example"
        )
        assert (
            client.get(f"/api/v1/clients/{saved_client['id']}", headers=headers).json()[
                "contact"
            ]["email"]
            == "changed@acme.example"
        )
        updated = client.patch(
            f"/api/v1/drafts/{draft['id']}",
            headers=headers,
            json={"expected_revision": 1, "notes": "note"},
        ).json()
        assert updated["line_items"][0]["id"] == draft["line_items"][0]["id"]


def test_tax_defaults_refresh_from_profile_until_tax_is_explicitly_selected(
    profile_api,
):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        client.put("/api/v1/issuer-profile", json={}, headers=headers)
        client.put(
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
        draft = client.post("/api/v1/drafts", json={}, headers=headers).json()
        assert draft["tax"]["rate"] == "18"
        client.patch(
            "/api/v1/tax-profile",
            headers=headers,
            json={
                "gst": {
                    "registered": True,
                    "gstin": "07ABCDE1234F1Z5",
                    "default_tax_rate": "12",
                }
            },
        )
        path = f"/api/v1/drafts/{draft['id']}"
        assert client.get(path, headers=headers).json()["tax"]["rate"] == "12"
        client.patch(
            path,
            headers=headers,
            json={"expected_revision": 1, "tax": {"enabled": True, "rate": "5"}},
        )
        assert client.get(path, headers=headers).json()["tax"]["rate"] == "5"


def test_parallel_autosaves_do_not_overwrite_a_newer_revision(profile_api):
    from concurrent.futures import ThreadPoolExecutor

    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        draft = client.post("/api/v1/drafts", headers=headers, json={}).json()
    path = f"/api/v1/drafts/{draft['id']}"

    def save(note):
        with TestClient(application) as client:
            return client.patch(
                path, headers=headers, json={"expected_revision": 1, "notes": note}
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, ("Tab A", "Tab B")))
    assert sorted(result.status_code for result in results) == [200, 409]
    winner = next(result.json() for result in results if result.status_code == 200)
    with TestClient(application) as client:
        assert client.get(path, headers=headers).json() == winner
    assert winner["revision"] == 2


def test_deleted_unissued_client_does_not_make_its_draft_unreadable(profile_api):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        customer = client.post(
            "/api/v1/clients",
            headers=headers,
            json={"display_name": "Temporary client"},
        ).json()
        draft = client.post(
            "/api/v1/drafts",
            headers=headers,
            json={
                "client_id": customer["id"],
                "overrides": {"client.contact.email": "alternate@example.com"},
            },
        ).json()
        assert (
            client.delete(
                f"/api/v1/clients/{customer['id']}", headers=headers
            ).status_code
            == 204
        )
        reopened = client.get(f"/api/v1/drafts/{draft['id']}", headers=headers)
        assert reopened.status_code == 200, reopened.text
        assert reopened.json()["client_id"] is None
        assert reopened.json()["resolved_client"] is None
        assert reopened.json()["overrides"] == draft["overrides"]
        replacement = client.post(
            "/api/v1/clients", headers=headers, json={"display_name": "Replacement"}
        ).json()
        continued = client.patch(
            f"/api/v1/drafts/{draft['id']}",
            headers=headers,
            json={"expected_revision": 1, "client_id": replacement["id"]},
        )
        assert continued.status_code == 200
        assert (
            continued.json()["resolved_client"]["contact"]["email"]
            == "alternate@example.com"
        )
