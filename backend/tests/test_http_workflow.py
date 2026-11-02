import socket
import threading
import time

import httpx2
import uvicorn
from test_finalization import new_draft, setup_billing


def test_full_billing_workflow_through_a_running_http_server(profile_api):
    """Local HTTP acceptance test: no ASGI transport or dependency overrides."""
    application, token = profile_api
    server = uvicorn.Server(
        uvicorn.Config(application, log_level="warning", lifespan="on")
    )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [listener]}, daemon=True
        )
        thread.start()
        try:
            deadline = time.monotonic() + 5
            while (
                not server.started and thread.is_alive() and time.monotonic() < deadline
            ):
                time.sleep(0.01)
            assert server.started, "Local API failed to start"
            headers = {"Authorization": f"Bearer {token()}"}
            path = "/api/v1/issuer-profile"
            with httpx2.Client(
                base_url=f"http://127.0.0.1:{port}", timeout=10
            ) as client:
                assert client.get("/openapi.json").status_code == 200
                assert client.get(path, headers=headers).status_code == 404
                saved = client.put(
                    path,
                    json={"display_name": "Network test practice"},
                    headers=headers,
                )
                assert saved.status_code == 200
                updated = client.patch(
                    path,
                    json={"payment_details": {"upi_id": "practice@bank"}},
                    headers=headers,
                )
                assert updated.status_code == 200
                retrieved = client.get(path, headers=headers)
                assert retrieved.json() == updated.json()
                assert retrieved.json()["display_name"] == "Network test practice"
                assert retrieved.json()["payment_details"]["upi_id"] == "practice@bank"
                assert retrieved.json()["id"] == saved.json()["id"]
                _, _, customer = setup_billing(client, headers)
                draft = new_draft(client, headers, customer)
                issued = client.post(
                    f"/api/v1/drafts/{draft['id']}/finalize",
                    headers={**headers, "Idempotency-Key": "http-workflow"},
                    json={"expected_revision": 1},
                )
                assert issued.status_code == 201, issued.text
                invoice = issued.json()["invoice"]
                invoice_path = f"/api/v1/invoices/{invoice['id']}"
                assert client.get(
                    invoice_path + "/pdf", headers=headers
                ).content.startswith(b"%PDF")
                paid = client.post(
                    invoice_path + "/mark-paid",
                    headers=headers,
                    json={"paid_date": "2026-04-05"},
                )
                assert paid.status_code == 200
                summary = client.get(
                    "/api/v1/dashboard/summary",
                    headers=headers,
                    params={"from": "2026-04-01", "to": "2026-04-30"},
                )
                assert summary.json()["currencies"][0]["paid_amount"] == "1500.15"
                assert (
                    client.get(
                        f"/api/v1/clients/{customer['id']}/invoices", headers=headers
                    ).json()["total"]
                    == 1
                )
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            assert not thread.is_alive(), "Local API failed to stop"
