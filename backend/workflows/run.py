"""Run with: uv run --env-file .env.test python -m workflows.run"""

import argparse
import hashlib
import json
import re
from copy import deepcopy
from datetime import UTC, date, datetime
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx2
from PIL import Image
from pypdf import PdfReader

from workflows.local import local_api, local_file_api

ROOT = Path(__file__).resolve().parent


class Walkthrough:
    def __init__(self, client, output, dataset, token, environment=None):
        self.environment = environment or (
            "Local Uvicorn HTTP + real disposable PostgreSQL + "
            "local signed JWT/JWKS issuer"
        )
        self.client, self.output, self.dataset, self.token = (
            client,
            output,
            dataset,
            token,
        )
        self.results = []
        self.checks = 0
        self.covered = set()
        self.spec = client.get("/openapi.json").json()
        self.routes = {
            (method.upper(), path)
            for path, operations in self.spec["paths"].items()
            if path.startswith("/api/v1/")
            for method in operations
            if method in {"get", "post", "put", "patch", "delete"}
        }

    def check(self, condition, message):
        self.checks += 1
        with (self.output / "checks.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(
                json.dumps(
                    {"case": self.case, "check": message, "passed": bool(condition)}
                )
                + "\n"
            )
        if not condition:
            raise AssertionError(message)

    def request(
        self, method, path, expected=200, *, code=None, actor="owner", **kwargs
    ):
        headers = dict(kwargs.pop("headers", {}))
        if actor != "anonymous":
            headers["Authorization"] = (
                f"Bearer {self.owner if actor == 'owner' else self.other}"
            )
        response = self.client.request(
            method, "/api/v1" + path, headers=headers, **kwargs
        )
        content_type = response.headers.get("content-type", "")
        is_binary = content_type.startswith(("application/pdf", "image/"))
        body = (
            {
                "bytes": len(response.content),
                "sha256": hashlib.sha256(response.content).hexdigest(),
            }
            if is_binary
            else response.json()
            if response.content
            else None
        )
        entry = {
            "case": self.case,
            "method": method,
            "path": path,
            "actor": actor,
            "query": kwargs.get("params"),
            "body": kwargs.get("json"),
            "idempotency_key": headers.get("Idempotency-Key"),
            "expected_status": expected,
            "status": response.status_code,
            "response": body,
        }
        with (self.output / "requests.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(entry) + "\n")
        self.check(
            response.status_code == expected,
            f"{method} {path}: expected {expected}, got {response.status_code}",
        )
        if code:
            self.check(body.get("code") == code, f"{method} {path}: error {code}")
        if response.status_code < 300 and actor == "owner":
            full_path = "/api/v1" + path
            if (method, full_path) in self.routes:
                self.covered.add((method, full_path))
            else:
                for verb, pattern in self.routes:
                    if verb == method and re.fullmatch(
                        re.sub(r"\{[^}]+\}", "[^/]+", pattern), full_path
                    ):
                        self.covered.add((verb, pattern))
        return response.content if is_binary else body

    def pdf(self, invoice, suffix=""):
        path = f"/invoices/{invoice['id']}"
        content = self.request("GET", path + "/pdf")
        (self.output / f"{self.case}{suffix}.pdf").write_bytes(content)
        self.check(content.startswith(b"%PDF"), "Export has a PDF header")
        reader = PdfReader(BytesIO(content))
        text = "\n".join(page.extract_text() for page in reader.pages)
        for value in (
            invoice["issuer_snapshot"]["name"],
            invoice["client_snapshot"]["name"],
            invoice["grand_total"],
            invoice["currency"],
            invoice["issue_date"],
        ):
            self.check(value in text, f"PDF contains saved fact: {value}")
        for line in invoice["line_items"]:
            self.check(
                line["description"].split(":")[0] in text,
                f"PDF contains line {line['position']}",
            )
        self.check(
            len(reader.pages) >= self.expected.get("minimum_pages", 1),
            "PDF has expected page count",
        )
        for index, page in enumerate(reader.pages, 1):
            self.check(
                f"Page {index}" in page.extract_text(), f"PDF page {index} footer"
            )
            if self.case == "long-invoice" and re.search(
                r"Service \d+:", page.extract_text()
            ):
                self.check(
                    "Description" in page.extract_text(),
                    f"PDF page {index} repeats table header",
                )
        if self.case == "long-invoice":
            last_page = reader.pages[-1].extract_text()
            self.check(
                all(
                    label in last_page
                    for label in ("Subtotal", "Payment details", "Notes")
                ),
                "Long invoice keeps closing summary together",
            )
        return text

    def execute(self, case):
        self.case = case["id"]
        self.expected = case["expected"]
        self.owner, self.other = self.token(), self.token()
        start = self.checks
        try:
            self.invoice_flow(case)
        except Exception as error:
            self.results.append(
                {
                    "case": self.case,
                    "status": "FAIL",
                    "checks": self.checks - start,
                    "failure": f"{type(error).__name__}: {error}",
                }
            )
        else:
            self.results.append(
                {"case": self.case, "status": "PASS", "checks": self.checks - start}
            )
        print(f"{self.results[-1]['status']}: {self.case}", flush=True)

    def invoice_flow(self, case):
        me = self.request("GET", "/me")
        self.check(
            self.request("PATCH", "/me", json={"display_name": "Workflow reviewer"})[
                "id"
            ]
            == me["id"],
            "Account updates preserve identity",
        )
        self.request("GET", "/settings")
        self.request("PATCH", "/settings", json={"timezone": "Asia/Kolkata"})
        self.request("GET", "/issuer-profile", 404)
        self.request("GET", "/tax-profile", 404)
        incomplete = None
        if case.get("incomplete"):
            incomplete = self.request("POST", "/drafts", 201, json=case["draft"])
            blocked = self.request(
                "POST",
                f"/drafts/{incomplete['id']}/finalize",
                422,
                headers={"Idempotency-Key": "issue"},
                json={"expected_revision": incomplete["revision"]},
                code="FINALIZATION_BLOCKED",
            )
            self.check(
                set(case["expected_blockers"])
                <= {e["path"] for e in blocked["errors"]},
                "Incomplete issuance reports all expected field blockers",
            )
            self.check(
                self.request("GET", "/invoices")["total"] == 0,
                "Failed finalization leaves no invoice",
            )
            self.check(
                self.request("GET", f"/drafts/{incomplete['id']}") == incomplete,
                "Failed finalization leaves saved draft unchanged",
            )
        self.request("PUT", "/issuer-profile", json=self.dataset["issuer"])
        self.request("PUT", "/tax-profile", json={})
        self.request("PATCH", "/tax-profile", json={"pan": "ABCDE1234F"})
        customer = self.request("POST", "/clients", 201, json=self.dataset["client"])
        cp = f"/clients/{customer['id']}"
        self.request("GET", "/issuer-profile")
        self.request("GET", "/tax-profile")
        if case.get("registered"):
            self.request(
                "PUT", "/tax-profile", json=self.dataset["registered_tax_profile"]
            )
        body = {
            "issue_date": "2026-04-01",
            "due_date": "2026-04-15",
            "client_id": customer["id"],
            **deepcopy(case.get("repair", case["draft"])),
        }
        if "repeat_line" in case:
            repeat = case["repeat_line"]
            body["line_items"] = [
                {
                    "description": repeat["description"].format(index=index),
                    "quantity_value": repeat["quantity_value"],
                    "unit_rate": repeat["unit_rate"],
                }
                for index in range(1, repeat["count"] + 1)
            ]
        if incomplete:
            draft = self.request(
                "PATCH",
                f"/drafts/{incomplete['id']}",
                json={**body, "expected_revision": incomplete["revision"]},
            )
        else:
            initial = deepcopy(body)
            if self.case == "multiple-services":
                initial["line_items"] = [
                    {
                        "description": "Temporary service",
                        "quantity_value": "1",
                        "unit_rate": "1",
                    }
                ]
            if case.get("registered"):
                initial.pop("tax", None)
                for line in initial["line_items"]:
                    line.pop("sac_code", None)
            draft = self.request("POST", "/drafts", 201, json=initial)
        dp = f"/drafts/{draft['id']}"
        self.check(self.request("GET", dp) == draft, "Created draft can be reopened")
        if case.get("registered"):
            self.check(
                draft["tax"]["enabled"] and draft["tax"]["rate"] == "18",
                "New draft resolves saved GST defaults",
            )
            blocked = self.request(
                "POST",
                dp + "/finalize",
                422,
                code="FINALIZATION_BLOCKED",
                headers={"Idempotency-Key": "tax-repair"},
                json={"expected_revision": draft["revision"]},
            )
            self.check(
                {"tax.place_of_supply", "line_items.0.sac_code"}
                <= {error["path"] for error in blocked["errors"]},
                "GST issuance blocks missing place of supply and SAC",
            )
        if self.case == "multiple-services" or case.get("registered"):
            previous_lines = draft["line_items"]
            draft = self.request(
                "PATCH", dp, json={**body, "expected_revision": draft["revision"]}
            )
            self.check(
                len(draft["line_items"]) == len(body["line_items"]),
                "Line collection update replaces all saved items",
            )
            self.check(
                {line["id"] for line in previous_lines}.isdisjoint(
                    line["id"] for line in draft["line_items"]
                ),
                "Replacing lines creates independent IDs",
            )
            self.check(
                self.request("GET", dp) == draft,
                "Reopened draft reflects line collection update",
            )
        if self.case == "profile-override":
            master = self.request(
                "PATCH",
                cp,
                json={
                    "contact": {
                        "email": "new-master@example.com",
                        "phone": "+91 3300000000",
                    }
                },
            )
            refreshed = self.request("GET", dp)
            self.check(
                master["contact"]["email"] == "new-master@example.com",
                "Invoice overrides do not write into saved client",
            )
            self.check(
                refreshed["resolved_client"]["contact"]["email"]
                == "invoice-only@example.com",
                "Draft override survives saved profile refresh",
            )
            self.check(
                refreshed["resolved_client"]["contact"]["phone"] == "+91 3300000000",
                "Non-overridden fields refresh from saved profile",
            )
            self.check(
                refreshed["resolved_client"]["billing_address"]["city"] == "Mumbai",
                "Sparse city override preserves other address fields",
            )
        saved = self.request(
            "PATCH",
            dp,
            json={
                "expected_revision": draft["revision"],
                "notes": body.get("notes", "Saved during workflow review."),
            },
        )
        self.check(
            saved["revision"] == draft["revision"] + 1, "Autosave advances revision"
        )
        self.check(
            saved["line_items"] == draft["line_items"],
            "Notes-only save preserves line IDs and order",
        )
        self.request(
            "PATCH",
            dp,
            409,
            code="STALE_DRAFT_REVISION",
            json={"expected_revision": draft["revision"], "notes": "stale editor"},
        )
        self.request(
            "POST",
            dp + "/finalize",
            409,
            code="STALE_DRAFT_REVISION",
            headers={"Idempotency-Key": "stale-finalize"},
            json={"expected_revision": draft["revision"]},
        )
        self.check(
            self.request("GET", dp) == saved,
            "Rejected stale commands preserve saved draft",
        )
        for key in ("subtotal", "tax_total", "grand_total", "tax_components"):
            if key in self.expected:
                self.check(
                    saved[key] == self.expected[key],
                    f"Draft {key} matches worked expectation",
                )
        self.request(
            "POST", dp + "/finalize", 422, json={"expected_revision": saved["revision"]}
        )
        command = {"expected_revision": saved["revision"]}
        result = self.request(
            "POST",
            dp + "/finalize",
            201,
            headers={"Idempotency-Key": "issue"},
            json=command,
        )
        invoice = result["invoice"]
        ip = f"/invoices/{invoice['id']}"
        self.check(
            invoice["invoice_number_display"] == "001",
            "Only committed issuance allocates first number",
        )
        self.check(
            invoice["financial_year"] == self.expected.get("financial_year", "2026-27"),
            "Invoice uses expected April-March financial year",
        )
        for key in ("subtotal", "tax_total", "grand_total", "tax_components"):
            if key in self.expected:
                self.check(
                    invoice[key] == self.expected[key],
                    f"Final {key} matches worked expectation",
                )
        if "line_totals" in self.expected:
            self.check(
                [line["line_total"] for line in invoice["line_items"]]
                == self.expected["line_totals"],
                "Final ordered line amounts match independent expectations",
            )
        replay = self.request(
            "POST",
            dp + "/finalize",
            201,
            headers={"Idempotency-Key": "issue"},
            json=command,
        )
        self.check(
            replay == result,
            "Lost-response retry returns the original finalization result",
        )
        self.request(
            "POST",
            dp + "/finalize",
            409,
            code="IDEMPOTENCY_KEY_REUSED",
            headers={"Idempotency-Key": "issue"},
            json={"expected_revision": saved["revision"] + 1},
        )
        self.request(
            "POST",
            dp + "/finalize",
            409,
            code="DRAFT_FINALIZED",
            headers={"Idempotency-Key": "different-intent"},
            json=command,
        )
        self.request(
            "PATCH",
            dp,
            409,
            code="DRAFT_FINALIZED",
            json={**command, "notes": "late edit"},
        )
        self.request("DELETE", dp, 409, code="DRAFT_FINALIZED")
        self.check(
            self.request("GET", "/drafts")["total"] == 0, "Finalized draft is retired"
        )
        self.check(
            self.request("GET", ip) == invoice,
            "Finalized invoice can be retrieved unchanged",
        )
        self.request("PATCH", ip, 405, json={"notes": "tamper"})
        self.request("DELETE", ip, 405)
        self.check(
            self.request("GET", "/invoices")["total"] == 1,
            "Retries did not create duplicate invoices",
        )
        (self.output / f"{self.case}.invoice.json").write_text(
            json.dumps(invoice, indent=2), encoding="utf-8"
        )
        original_pdf_text = self.pdf(invoice)
        selected = self.request(
            "GET", ip + "/pdf", params={"template_id": "standard-v1"}
        )
        self.check(
            "\n".join(p.extract_text() for p in PdfReader(BytesIO(selected)).pages)
            == original_pdf_text,
            "Explicit template renders the same invoice facts",
        )
        self.request(
            "GET",
            ip + "/pdf",
            422,
            code="UNKNOWN_TEMPLATE",
            params={"template_id": "missing"},
        )
        if self.case == "historical-invoice":
            self.request("PATCH", cp, json={"display_name": "Changed client"})
            self.request(
                "PATCH",
                "/issuer-profile",
                json={
                    "display_name": "Changed issuer",
                    "payment_details": {"upi_id": "changed@bank"},
                },
            )
            self.request(
                "PUT", "/tax-profile", json=self.dataset["registered_tax_profile"]
            )
            self.check(
                self.request("GET", ip) == invoice,
                "Master edits preserve entire historical invoice",
            )
            self.check(
                self.pdf(invoice, "-after-profile-change") == original_pdf_text,
                "Historical PDF facts survive issuer/client/tax/payment changes",
            )
        self.payment_and_reports(invoice, cp, result, dp, command)
        self.copy_and_clients(invoice, cp)
        self.isolation(ip, dp, cp, customer)

    def payment_and_reports(self, invoice, cp, result, dp, command):
        ip = f"/invoices/{invoice['id']}"
        scope = {"from": "2025-01-01", "to": "2026-12-31"}
        self.request("POST", ip + "/mark-paid", json={"paid_date": "2026-04-20"})
        paid = self.request("GET", ip)
        self.check(
            paid == {**invoice, "payment_status": "paid", "paid_date": "2026-04-20"},
            "Payment changes only operational metadata",
        )
        replay = self.request(
            "POST",
            dp + "/finalize",
            201,
            headers={"Idempotency-Key": "issue"},
            json=command,
        )
        self.check(
            replay == result,
            "Finalize replay retains original response after payment changes",
        )
        listed = self.request(
            "GET",
            "/invoices",
            params={
                **scope,
                "payment_status": "paid",
                "client_id": invoice["client_id"],
                "page_size": 1,
                "sort": "amount",
            },
        )
        self.check(
            listed["total"] == 1 and listed["items"] == [paid],
            "Filtered invoice list shows paid invoice",
        )
        self.check(
            self.request("GET", cp + "/invoices")["items"] == [paid],
            "Client history shows invoice",
        )
        for endpoint in ("/invoices/summary", "/dashboard/summary"):
            summary = self.request("GET", endpoint, params=scope)
            self.check(
                summary["invoice_count"] == 1, "Summary counts saved invoice once"
            )
            self.check(
                summary["currencies"]
                == [
                    {
                        "currency": invoice["currency"],
                        "invoice_count": 1,
                        "billed_amount": invoice["grand_total"],
                        "paid_amount": invoice["grand_total"],
                        "unpaid_amount": "0.00",
                    }
                ],
                "Summary uses saved amounts and current payment state",
            )
        self.check(
            self.request(
                "GET",
                "/invoices/summary",
                params={"from": "2024-01-01", "to": "2024-01-31"},
            )["invoice_count"]
            == 0,
            "Summary dates are independent of invoice list",
        )
        self.check(
            self.request("GET", cp)["metrics"]["invoice_count"] == 1,
            "Client metrics reflect issuance",
        )
        self.request("POST", ip + "/mark-unpaid")
        self.check(
            self.request("GET", ip) == invoice,
            "Mark-unpaid clears paid date and preserves facts",
        )

    def copy_and_clients(self, invoice, cp):
        ip = f"/invoices/{invoice['id']}"
        key = {"Idempotency-Key": "copy"}
        copied = self.request("POST", ip + "/create-draft", 201, headers=key)
        self.check(
            self.request("POST", ip + "/create-draft", 201, headers=key) == copied,
            "Copy retry creates only one new draft",
        )
        copy_path = f"/drafts/{copied['draft_id']}"
        draft = self.request("GET", copy_path)
        self.check(
            draft["resolved_client"]["display_name"]
            == invoice["client_snapshot"]["name"],
            "Copy reuses historical client values",
        )
        self.check(
            {line["id"] for line in draft["line_items"]}.isdisjoint(
                line["id"] for line in invoice["line_items"]
            ),
            "Copy has independent line IDs",
        )
        self.check(
            draft["issue_date"]
            == datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
            "Copy starts with today's issue date in account timezone",
        )
        if invoice["due_date"]:
            self.check(
                date.fromisoformat(draft["due_date"])
                - date.fromisoformat(draft["issue_date"])
                == date.fromisoformat(invoice["due_date"])
                - date.fromisoformat(invoice["issue_date"]),
                "Copy preserves historical due-date interval",
            )
        self.check(
            draft["grand_total"] == invoice["grand_total"],
            "Copy retains reusable billing amounts",
        )
        self.request("DELETE", copy_path, 204)
        self.request("GET", copy_path, 404)
        self.request("DELETE", cp, 409, code="CLIENT_HAS_INVOICE_HISTORY")
        self.request("POST", cp + "/archive")
        self.check(
            self.request("GET", "/clients")["total"] == 0,
            "Archived clients leave default active list",
        )
        self.check(
            self.request("GET", "/clients", params={"status": "archived"})["total"]
            == 1,
            "Archived client remains listed with explicit state",
        )
        self.request(
            "POST",
            "/drafts",
            409,
            code="CLIENT_ARCHIVED",
            json={"client_id": invoice["client_id"]},
        )
        self.request(
            "POST",
            ip + "/create-draft",
            409,
            code="CLIENT_ARCHIVED",
            headers={"Idempotency-Key": "archived-copy"},
        )
        self.check(
            self.request("GET", ip) == invoice, "Archiving does not alter invoice"
        )
        self.request("POST", cp + "/restore")
        self.check(
            self.request("GET", "/clients/summary")["served_clients"] == 1,
            "Client summary retains invoice relationship",
        )
        self.check(
            self.request(
                "GET",
                "/clients",
                params={
                    "search": "Changed"
                    if self.case == "historical-invoice"
                    else "Example",
                    "page_size": 1,
                    "sort": "-display_name",
                },
            )["total"]
            == 1,
            "Client search, sort and pagination remain usable",
        )
        unused = self.request("POST", "/clients", 201, json={"display_name": "Unused"})
        orphan = self.request("POST", "/drafts", 201, json={"client_id": unused["id"]})
        self.request("DELETE", f"/clients/{unused['id']}", 204)
        orphan_path = f"/drafts/{orphan['id']}"
        self.check(
            self.request("GET", orphan_path)["client_id"] is None,
            "Deleting unused client preserves readable draft with cleared reference",
        )
        self.request("DELETE", orphan_path, 204)

    def isolation(self, ip, dp, cp, customer):
        targets = [
            ("GET", ip, None),
            ("GET", ip + "/pdf", None),
            ("POST", ip + "/mark-paid", {"paid_date": "2026-04-20"}),
            ("POST", ip + "/mark-unpaid", None),
            ("POST", ip + "/create-draft", None),
            ("GET", dp, None),
            ("PATCH", dp, {"expected_revision": 1}),
            ("DELETE", dp, None),
            ("POST", dp + "/finalize", {"expected_revision": 1}),
            ("GET", cp, None),
            ("PATCH", cp, {"display_name": "intruder"}),
            ("DELETE", cp, None),
            ("GET", cp + "/invoices", None),
            ("POST", cp + "/archive", None),
            ("POST", cp + "/restore", None),
        ]
        for method, path, body in targets:
            self.request(
                method,
                path,
                404,
                actor="other",
                json=body,
                headers={"Idempotency-Key": "other-account"},
            )
        self.request(
            "POST", "/drafts", 404, actor="other", json={"client_id": customer["id"]}
        )
        for collection in ("/clients", "/drafts", "/invoices"):
            self.check(
                self.request("GET", collection, actor="other")["total"] == 0,
                "Other account cannot list owned records",
            )

    def contract_edges(self):
        self.case = "contract-edges"
        self.owner, self.other = self.token(), self.token()
        start = self.checks
        try:
            for method, path in sorted(self.routes):
                concrete = re.sub(
                    r"\{[^}]+\}", "11111111-1111-4111-8111-111111111111", path
                )
                self.request(
                    method,
                    concrete.removeprefix("/api/v1"),
                    401,
                    actor="anonymous",
                    json={},
                )
            self.request("POST", "/drafts", 422, json={"grand_total": "0.01"})
            self.request(
                "POST",
                "/drafts",
                422,
                json={"account_id": "11111111-1111-4111-8111-111111111111"},
            )
            self.request(
                "POST", "/drafts", 422, json={"line_items": [{"unit_rate": 12.34}]}
            )
            self.request(
                "POST", "/drafts", 422, json={"issue_date": "2026-04-01T00:00:00Z"}
            )
            self.request(
                "GET",
                "/invoices",
                422,
                params={"from": "2026-05-01", "to": "2026-04-01"},
            )
            self.request("PUT", "/issuer-profile", json=self.dataset["issuer"])
            image = BytesIO()
            Image.new("RGB", (160, 40), "navy").save(image, "PNG")
            asset = self.request(
                "POST",
                "/assets",
                201,
                params={"purpose": "logo"},
                headers={"Content-Type": "image/png"},
                content=image.getvalue(),
            )
            ap = f"/assets/{asset['id']}"
            content = self.request("GET", ap)
            self.check(
                content.startswith(b"\x89PNG"),
                "Owned asset is retrievable as a PNG",
            )
            self.request("GET", ap, 404, actor="other")
            self.request("DELETE", ap, 404, actor="other")
            self.request(
                "PATCH",
                "/issuer-profile",
                json={"branding": {"logo_asset_id": asset["id"]}},
            )
            self.request("DELETE", ap, 409)
            self.request(
                "PATCH", "/issuer-profile", json={"branding": {"logo_asset_id": None}}
            )
            self.request("DELETE", ap, 204)
            self.request("PUT", "/tax-profile", json={})
            customer = self.request(
                "POST", "/clients", 201, json=self.dataset["client"]
            )
            for currency, rate in (("INR", "100"), ("USD", "42.50")):
                draft = self.request(
                    "POST",
                    "/drafts",
                    201,
                    json={
                        "client_id": customer["id"],
                        "issue_date": "2026-04-01",
                        "currency": currency,
                        "line_items": [
                            {
                                "description": "Currency check",
                                "quantity_value": "1",
                                "unit_rate": rate,
                            }
                        ],
                    },
                )
                self.request(
                    "POST",
                    f"/drafts/{draft['id']}/finalize",
                    201,
                    json={"expected_revision": draft["revision"]},
                    headers={"Idempotency-Key": currency},
                )
            summary = self.request(
                "GET",
                "/dashboard/summary",
                params={"from": "2026-04-01", "to": "2026-04-30"},
            )
            self.check(
                summary["currencies"]
                == [
                    {
                        "currency": "INR",
                        "invoice_count": 1,
                        "billed_amount": "100.00",
                        "paid_amount": "0.00",
                        "unpaid_amount": "100.00",
                    },
                    {
                        "currency": "USD",
                        "invoice_count": 1,
                        "billed_amount": "42.50",
                        "paid_amount": "0.00",
                        "unpaid_amount": "42.50",
                    },
                ],
                "Same-account summary keeps currencies in separate buckets",
            )
        except Exception as error:
            self.results.append(
                {
                    "case": self.case,
                    "status": "FAIL",
                    "checks": self.checks - start,
                    "failure": f"{type(error).__name__}: {error}",
                }
            )
        else:
            self.results.append(
                {"case": self.case, "status": "PASS", "checks": self.checks - start}
            )
        print(f"{self.results[-1]['status']}: {self.case}", flush=True)

    def report(self):
        missing = [f"{m} {p}" for m, p in sorted(self.routes - self.covered)]
        report = {
            "source": self.dataset["source"],
            "results": self.results,
            "checks": self.checks,
            "successful_operations": len(self.covered),
            "documented_operations": len(self.routes),
            "unexercised_operations": missing,
            "environment": self.environment,
            "limitations": [
                "Hosted authentication and deployment not tested.",
                "Visual PDF acceptance is a separate manual review.",
                "Concurrency and injected storage rollback: regression suite.",
            ],
        }
        (self.output / "report.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        lines = [
            "# Local API workflow results",
            "",
            f"Source: {self.dataset['source']}",
            "",
            report["environment"],
            "",
            f"{self.checks} checks; {len(self.covered)}/{len(self.routes)} "
            "operations exercised successfully.",
            "",
            "| Scenario | Result | Checks |",
            "| --- | --- | --- |",
        ]
        lines.extend(
            f"| {r['case']} | {r['status']} | {r['checks']} |" for r in self.results
        )
        for result in self.results:
            if "failure" in result:
                lines.extend(["", f"- {result['case']}: {result['failure']}"])
        lines.extend(["", "## Exported PDFs", ""])
        lines.extend(
            f"- [{path.stem}]({path.name})"
            for path in sorted(self.output.glob("*.pdf"))
        )
        lines.extend(
            [
                "",
                "Unexercised operations: " + (", ".join(missing) or "none"),
                "",
                "Request/status/body: requests.jsonl. Behavioral checks: checks.jsonl.",
                "Tokens and database connection strings are not recorded.",
                "",
                "## Verification limits",
                "",
            ]
        )
        lines.extend("- " + limit for limit in report["limitations"])
        (self.output / "report.md").write_text(
            "\n".join(lines) + "\n", encoding="utf-8"
        )
        return not missing and all(r["status"] == "PASS" for r in self.results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=ROOT / "dataset.json")
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--storage", choices=("postgresql", "local-sqlite"), default="postgresql"
    )
    args = parser.parse_args()
    output = args.output or ROOT.parent.parent / "output" / "workflow" / datetime.now(
        UTC
    ).strftime("%Y%m%dT%H%M%S%fZ")
    output.mkdir(parents=True, exist_ok=False)
    dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
    (output / "dataset.json").write_text(
        json.dumps(dataset, indent=2), encoding="utf-8"
    )
    environment = local_file_api if args.storage == "local-sqlite" else local_api
    description = (
        "Local Uvicorn HTTP + SQLite file + signed local JWT issuer"
        if args.storage == "local-sqlite"
        else None
    )
    with (
        environment() as (url, token),
        httpx2.Client(base_url=url, timeout=30) as client,
    ):
        workflow = Walkthrough(client, output, dataset, token, description)
        for case in dataset["cases"]:
            workflow.execute(case)
        workflow.contract_edges()
        passed = workflow.report()
    print(f"Evidence: {output.resolve()}")
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
