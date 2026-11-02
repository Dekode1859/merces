from io import BytesIO

from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader
from reportlab.platypus.doctemplate import LayoutError
from test_finalization import new_draft, setup_billing


def test_pdf_export_uses_saved_invoice_content_and_supports_multiple_pages(
    profile_api, tmp_path
):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        _, _, customer = setup_billing(client, headers)
        logo = BytesIO()
        Image.new("RGB", (200, 60), "navy").save(logo, "PNG")
        uploaded = client.post(
            "/api/v1/assets?purpose=logo",
            headers={**headers, "Content-Type": "image/png"},
            content=logo.getvalue(),
        ).json()
        client.patch(
            "/api/v1/issuer-profile",
            headers=headers,
            json={"branding": {"logo_asset_id": uploaded["id"]}},
        )
        draft = new_draft(
            client,
            headers,
            customer,
            line_items=[
                {
                    "description": f"Service {index}: research & planning <confirmed>",
                    "quantity_value": "1",
                    "unit_rate": "100.00",
                }
                for index in range(90)
            ],
        )
        invoice = client.post(
            f"/api/v1/drafts/{draft['id']}/finalize",
            headers={**headers, "Idempotency-Key": "pdf-issue"},
            json={"expected_revision": 1},
        ).json()["invoice"]
        path = f"/api/v1/invoices/{invoice['id']}/pdf"
        exported = client.get(path, headers=headers)
        assert exported.status_code == 200, exported.text
        assert exported.headers["content-type"].startswith("application/pdf")
        reader = PdfReader(BytesIO(exported.content))
        assert len(reader.pages) > 1
        assert len(reader.pages[0].images) == 1
        artifact = tmp_path / "invoice-qa.pdf"
        artifact.write_bytes(exported.content)
        print(f"PDF_QA: {artifact}")
        text = "\n".join(page.extract_text() for page in reader.pages)
        assert "Example Consulting" in text
        assert "Service 89" in text
        assert "9000.00" in text
        assert "<confirmed>" in text
        client.patch(
            f"/api/v1/clients/{customer['id']}",
            headers=headers,
            json={"display_name": "Changed"},
        )
        retry = PdfReader(BytesIO(client.get(path, headers=headers).content))
        assert "\n".join(page.extract_text() for page in retry.pages) == text
        assert (
            client.get(f"/api/v1/invoices/{invoice['id']}", headers=headers).json()
            == invoice
        )
        client.patch(
            "/api/v1/issuer-profile",
            headers=headers,
            json={"branding": {"logo_asset_id": None}},
        )
        assert (
            client.delete(
                f"/api/v1/assets/{uploaded['id']}", headers=headers
            ).status_code
            == 409
        )


def test_pdf_template_selection_does_not_change_the_saved_invoice(profile_api):
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        _, _, customer = setup_billing(client, headers)
        draft = new_draft(client, headers, customer)
        invoice = client.post(
            f"/api/v1/drafts/{draft['id']}/finalize",
            headers={**headers, "Idempotency-Key": "template-selection"},
            json={"expected_revision": 1},
        ).json()["invoice"]
        path = f"/api/v1/invoices/{invoice['id']}"
        rejected = client.get(path + "/pdf?template_id=missing", headers=headers)
        assert rejected.status_code == 422
        assert rejected.json()["code"] == "UNKNOWN_TEMPLATE"
        selected = client.get(path + "/pdf?template_id=standard-v1", headers=headers)
        assert selected.status_code == 200
        assert selected.content.startswith(b"%PDF")
        assert client.get(path, headers=headers).json() == invoice


def test_failed_pdf_export_can_retry_without_changing_invoice(profile_api, monkeypatch):
    from app.invoices.templates.standard_v1 import SimpleDocTemplate

    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        _, _, customer = setup_billing(client, headers)
        draft = new_draft(client, headers, customer)
        command_headers = {**headers, "Idempotency-Key": "export-recovery"}
        result = client.post(
            f"/api/v1/drafts/{draft['id']}/finalize",
            headers=command_headers,
            json={"expected_revision": 1},
        ).json()
        invoice = result["invoice"]
        path = f"/api/v1/invoices/{invoice['id']}"

        def fail_build(*args, **kwargs):
            raise LayoutError("Injected export failure")

        with monkeypatch.context() as patch:
            patch.setattr(SimpleDocTemplate, "build", fail_build)
            failed = client.get(path + "/pdf", headers=headers)
        assert failed.status_code == 503
        assert failed.json()["code"] == "PDF_RENDER_FAILED"
        assert client.get(path, headers=headers).json() == invoice
        assert client.get("/api/v1/invoices", headers=headers).json()["total"] == 1
        retried = client.get(path + "/pdf", headers=headers)
        assert retried.status_code == 200
        assert retried.content.startswith(b"%PDF")
        replay = client.post(
            f"/api/v1/drafts/{draft['id']}/finalize",
            headers=command_headers,
            json={"expected_revision": 1},
        )
        assert replay.json() == result


def test_long_invoice_keeps_closing_summary_together(profile_api):
    import json
    from pathlib import Path

    dataset = json.loads((Path("workflows") / "dataset.json").read_text())
    scenario = next(case for case in dataset["cases"] if case["id"] == "long-invoice")
    repeat = scenario["repeat_line"]
    application, token = profile_api
    headers = {"Authorization": f"Bearer {token()}"}
    with TestClient(application) as client:
        assert (
            client.put(
                "/api/v1/issuer-profile", headers=headers, json=dataset["issuer"]
            ).status_code
            == 200
        )
        assert (
            client.put(
                "/api/v1/tax-profile", headers=headers, json={"pan": "ABCDE1234F"}
            ).status_code
            == 200
        )
        customer = client.post(
            "/api/v1/clients", headers=headers, json=dataset["client"]
        ).json()
        draft = new_draft(
            client,
            headers,
            customer,
            notes=scenario["draft"]["notes"],
            due_date="2026-04-15",
            line_items=[
                {
                    "description": repeat["description"].format(index=index),
                    "quantity_value": repeat["quantity_value"],
                    "unit_rate": repeat["unit_rate"],
                }
                for index in range(1, repeat["count"] + 1)
            ],
        )
        invoice = client.post(
            f"/api/v1/drafts/{draft['id']}/finalize",
            headers={**headers, "Idempotency-Key": "summary-layout"},
            json={"expected_revision": 1},
        ).json()["invoice"]
        pdf = client.get(f"/api/v1/invoices/{invoice['id']}/pdf", headers=headers)
        assert pdf.status_code == 200
        last_page = PdfReader(BytesIO(pdf.content)).pages[-1].extract_text()
        assert "Subtotal" in last_page
        assert "Payment details" in last_page
        assert scenario["draft"]["notes"] in last_page
