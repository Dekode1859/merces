from fastapi.testclient import TestClient


def test_client_lifecycle_has_explicit_archive_and_independent_persistence(profile_api):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    path = "/api/v1/clients"
    with TestClient(application) as client:
        created = client.post(path, json={"display_name": "Acme"}, headers=headers)
        assert created.status_code == 201
        record = created.json()
        item = f"{path}/{record['id']}"
        assert client.get(item, headers=headers).json()["display_name"] == "Acme"
        listed = client.get(
            path, params={"search": "ac", "page_size": 1}, headers=headers
        ).json()
        assert listed["total"] == 1
        assert listed["items"][0]["id"] == record["id"]
        assert (
            client.post(item + "/archive", headers=headers).json()["status"]
            == "archived"
        )
        assert client.get(path, headers=headers).json()["total"] == 0
        summary = client.get(path + "/summary", headers=headers).json()
        assert summary["active_clients"] == 0
        assert summary["archived_clients"] == 1
        assert (
            client.post(item + "/restore", headers=headers).json()["status"] == "active"
        )
        changed = client.patch(
            item, json={"contact": {"email": "ap@acme.example"}}, headers=headers
        )
        assert changed.status_code == 200
        assert client.delete(item, headers=headers).status_code == 204
        assert client.get(item, headers=headers).status_code == 404
