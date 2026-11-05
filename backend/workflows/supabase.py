"""Seed two permanent development accounts and verify their hosted REST persistence.

Leaves one sample client/invoice per account for browser inspection. Temporary CRUD
records are deleted. Never truncates tables, drops schemas or deletes invoice history.
"""

import json
import os
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4

import httpx2
from PIL import Image

from app.development.identity import DevelopmentIdentityProvider
from app.main import create_app
from app.runtime import Runtime
from app.supabase_rest import SupabaseRest
from workflows.local import running_server


class Verification:
    def __init__(self, runtime, subjects):
        self.runtime = runtime
        self.subjects = subjects
        self.headers = [
            {
                "Authorization": "Bearer "
                + DevelopmentIdentityProvider(runtime.signing_key, subject).issue()[
                    "access_token"
                ]
            }
            for subject in subjects
        ]
        self.checks = []
        self.run_id = uuid4().hex

    def request(self, client, actor, method, path, expected=200, **kwargs):
        headers = {**self.headers[actor], **kwargs.pop("headers", {})}
        reply = client.request(method, "/api/v1" + path, headers=headers, **kwargs)
        if reply.status_code != expected:
            code = reply.json().get("code", "UNEXPECTED_RESPONSE")
            raise RuntimeError(
                f"{method} {path}: expected {expected}, "
                f"got {reply.status_code} ({code})"
            )
        self.checks.append(f"{method} {path}: {expected} (account {actor + 1})")
        if expected == 204:
            return None
        return (
            reply.json()
            if "json" in reply.headers.get("content-type", "")
            else reply.content
        )

    def all_items(self, client, actor, path):
        items = []
        page = 1
        while True:
            response = self.request(
                client, actor, "GET", path, params={"page": page, "page_size": 100}
            )
            items.extend(response["items"])
            if len(items) >= response["total"]:
                return items
            page += 1

    def seed(self, client, actor):
        label = "A" if actor == 0 else "B"
        marker = f"Supabase verification {label}"
        me = self.request(client, actor, "GET", "/me")
        if me["id"] != self.subjects[actor]:
            raise RuntimeError(
                "Development identity is already mapped to another account UUID."
            )
        if not me["display_name"]:
            self.request(client, actor, "PATCH", "/me", json={"display_name": marker})
        profile = client.get("/api/v1/issuer-profile", headers=self.headers[actor])
        if profile.status_code == 404:
            self.request(
                client,
                actor,
                "PUT",
                "/issuer-profile",
                json={
                    "display_name": marker + " Studio",
                    "billing_address": {
                        "line1": f"{actor + 1} Example Road",
                        "city": "Delhi",
                        "country": "IN",
                    },
                },
            )
        elif profile.status_code != 200:
            raise RuntimeError("Cannot read issuer profile.")
        tax = client.get("/api/v1/tax-profile", headers=self.headers[actor])
        if tax.status_code == 404:
            self.request(client, actor, "PUT", "/tax-profile", json={})
        elif tax.status_code != 200:
            raise RuntimeError("Cannot read tax profile.")
        self.request(client, actor, "GET", "/settings")
        customers = self.all_items(client, actor, "/clients")
        customer = next(
            (c for c in customers if c["display_name"] == marker + " Client"), None
        )
        if customer is None:
            customer = self.request(
                client,
                actor,
                "POST",
                "/clients",
                201,
                json={
                    "display_name": marker + " Client",
                    "billing_address": {
                        "line1": "8 Example Road",
                        "city": "Delhi",
                        "country": "IN",
                    },
                },
            )
        invoices = self.all_items(client, actor, "/invoices")
        invoice = next((i for i in invoices if i["notes"] == marker), None)
        if invoice is None:
            drafts = self.all_items(client, actor, "/drafts")
            draft = next((d for d in drafts if d["notes"] == marker), None)
            if draft is None:
                draft = self.request(
                    client,
                    actor,
                    "POST",
                    "/drafts",
                    201,
                    json={
                        "client_id": customer["id"],
                        "issue_date": "2026-11-03",
                        "notes": marker,
                        "tax": {"enabled": False},
                        "line_items": [
                            {
                                "description": marker + " service",
                                "quantity_value": "1",
                                "unit_rate": "101.00" if actor == 0 else "202.00",
                            }
                        ],
                    },
                )
            invoice = self.request(
                client,
                actor,
                "POST",
                f"/drafts/{draft['id']}/finalize",
                201,
                json={"expected_revision": draft["revision"]},
                headers={"Idempotency-Key": f"supabase-verification-{label}"},
            )["invoice"]
        customer = self.request(client, actor, "GET", f"/clients/{customer['id']}")
        return customer, invoice

    def exercise(self, client, actor, own, other):
        customer, invoice = own
        ip = f"/invoices/{invoice['id']}"
        cp = f"/clients/{customer['id']}"
        self.request(client, actor, "GET", ip + "/pdf")
        self.request(
            client, actor, "POST", ip + "/mark-paid", json={"paid_date": "2026-11-03"}
        )
        paid = self.request(client, actor, "GET", ip)
        assert paid["payment_status"] == "paid" and paid["paid_date"] == "2026-11-03"
        self.request(client, actor, "POST", ip + "/mark-unpaid")
        assert self.request(client, actor, "GET", ip) == invoice
        self.request(client, actor, "GET", cp + "/invoices")
        self.request(client, actor, "GET", "/clients/summary")
        self.request(client, actor, "GET", "/dashboard/summary")
        self.request(client, actor, "DELETE", cp, 409)
        self.request(client, actor, "POST", cp + "/archive")
        self.request(client, actor, "POST", cp + "/restore")
        copied = self.request(
            client,
            actor,
            "POST",
            ip + "/create-draft",
            201,
            headers={"Idempotency-Key": self.run_id + f"-copy-{actor}"},
        )
        draft_path = f"/drafts/{copied['draft_id']}"
        draft = self.request(client, actor, "GET", draft_path)
        self.request(client, 1 - actor, "GET", draft_path, 404)
        self.request(client, 1 - actor, "DELETE", draft_path, 404)
        saved = self.request(
            client,
            actor,
            "PATCH",
            draft_path,
            json={
                "expected_revision": draft["revision"],
                "notes": "Temporary autosave check",
            },
        )
        assert saved["revision"] == draft["revision"] + 1
        self.request(
            client,
            actor,
            "PATCH",
            draft_path,
            409,
            json={"expected_revision": draft["revision"], "notes": "Stale write"},
        )
        self.request(client, actor, "DELETE", draft_path, 204)
        self.request(client, actor, "GET", draft_path, 404)
        temporary = self.request(
            client, actor, "POST", "/clients", 201, json={"display_name": self.run_id}
        )
        tp = f"/clients/{temporary['id']}"
        self.request(
            client, actor, "PATCH", tp, json={"display_name": "Temporary changed"}
        )
        self.request(client, actor, "DELETE", tp, 204)
        self.request(client, actor, "GET", tp, 404)
        image = BytesIO()
        Image.new("RGB", (16, 16), "navy").save(image, "PNG")
        asset = self.request(
            client,
            actor,
            "POST",
            "/assets",
            201,
            params={"purpose": "logo"},
            content=image.getvalue(),
            headers={"Content-Type": "image/png"},
        )
        ap = f"/assets/{asset['id']}"
        assert self.request(client, actor, "GET", ap).startswith(b"\x89PNG")
        self.request(client, 1 - actor, "GET", ap, 404)
        self.request(client, 1 - actor, "DELETE", ap, 404)
        self.request(client, actor, "DELETE", ap, 204)
        self.request(client, actor, "GET", ap, 404)
        other_customer, other_invoice = other
        oc = f"/clients/{other_customer['id']}"
        oi = f"/invoices/{other_invoice['id']}"
        for method, path, body in [
            ("GET", oc, None),
            ("PATCH", oc, {"display_name": "Wrong account"}),
            ("DELETE", oc, None),
            ("POST", oc + "/archive", None),
            ("POST", oc + "/restore", None),
            ("GET", oc + "/invoices", None),
            ("GET", oi, None),
            ("GET", oi + "/pdf", None),
            ("POST", oi + "/mark-paid", {"paid_date": "2026-11-03"}),
            ("POST", oi + "/mark-unpaid", None),
            ("POST", oi + "/create-draft", None),
            ("POST", "/drafts", {"client_id": other_customer["id"]}),
        ]:
            self.request(
                client,
                actor,
                method,
                path,
                404,
                json=body,
                headers={"Idempotency-Key": self.run_id + "-isolation"},
            )
        for path, foreign_id in [
            ("/clients", other_customer["id"]),
            ("/invoices", other_invoice["id"]),
        ]:
            assert foreign_id not in {
                r["id"] for r in self.all_items(client, actor, path)
            }
        return [tp, draft_path, ap]

    def run(self):
        with (
            running_server(create_app(runtime=self.runtime)) as url,
            httpx2.Client(base_url=url, timeout=120) as client,
        ):
            seeded = []
            for actor in range(2):
                seeded.append(self.seed(client, actor))
                print(f"Account {actor + 1}: permanent sample data ready.", flush=True)
            deleted = []
            for actor in range(2):
                deleted.append(
                    self.exercise(client, actor, seeded[actor], seeded[1 - actor])
                )
                print(
                    f"Account {actor + 1}: CRUD and isolation checks passed.",
                    flush=True,
                )
            seeded = [
                (
                    self.request(client, actor, "GET", f"/clients/{data[0]['id']}"),
                    data[1],
                )
                for actor, data in enumerate(seeded)
            ]
        # Recreate the complete API and REST store; verify remote state survives.
        with (
            running_server(create_app(runtime=self.runtime)) as url,
            httpx2.Client(base_url=url, timeout=120) as client,
        ):
            for actor in range(2):
                customer, invoice = seeded[actor]
                assert (
                    self.request(client, actor, "GET", f"/invoices/{invoice['id']}")
                    == invoice
                )
                assert (
                    self.request(client, actor, "GET", f"/clients/{customer['id']}")
                    == customer
                )
                for path in deleted[actor]:
                    self.request(client, actor, "GET", path, 404)
        return seeded


def verify_public_access(runtime, key):
    if not key:
        raise RuntimeError(
            "Set SUPABASE_PUBLISHABLE_KEY to verify direct public access is denied."
        )
    # Confirm the selected schema is usable before interpreting any denied probe.
    api = SupabaseRest(
        runtime.supabase_url, runtime.supabase_secret_key, runtime.supabase_schema
    )
    try:
        api.request("GET", "accounts", params={"select": "id", "limit": 1})
        paths = api.request("GET", "")["paths"]
        for name in (
            "merces_resolve_account",
            "merces_commit_records",
            "merces_auth_begin",
            "merces_auth_consume",
            "merces_auth_create_session",
            "merces_auth_session",
            "merces_auth_revoke",
        ):
            if f"/rpc/{name}" not in paths:
                raise RuntimeError(f"Required RPC is unavailable: {name}")
    finally:
        api.close()
    headers = {
        "apikey": key,
        "Accept-Profile": runtime.supabase_schema,
        "Content-Profile": runtime.supabase_schema,
        "Content-Type": "application/json",
    }
    if not key.startswith("sb_publishable_"):
        headers["Authorization"] = f"Bearer {key}"
    with httpx2.Client(timeout=20) as client:
        for resource, body in [
            ("accounts?select=id&limit=1", None),
            (
                "rpc/merces_commit_records",
                {"p_account": runtime.subject, "p_revision": 0, "p_operations": []},
            ),
        ]:
            reply = client.request(
                "GET" if body is None else "POST",
                api.url + resource,
                json=body,
                headers=headers,
            )
            if reply.is_success:
                raise RuntimeError("Public Data API access was unexpectedly allowed.")
            try:
                sqlstate = reply.json().get("code")
            except (ValueError, AttributeError):
                sqlstate = None
            if reply.status_code not in (401, 403) or sqlstate != "42501":
                raise RuntimeError(
                    "Expected database permission denial; "
                    f"got HTTP {reply.status_code}."
                ) from None


def main():
    runtime = Runtime.environment(os.environ)
    if (
        runtime.mode != "development"
        or runtime.database_backend != "supabase-rest"
        or runtime.auth_mode != "development"
    ):
        raise RuntimeError(
            "This workflow requires development identities with supabase-rest storage."
        )
    subjects = [runtime.subject, str(UUID(os.environ["DEV_SECOND_ACCOUNT_ID"]))]
    if subjects[0] == subjects[1]:
        raise RuntimeError("Two different development account UUIDs are required.")
    verify_public_access(runtime, os.environ.get("SUPABASE_PUBLISHABLE_KEY", ""))
    verification = Verification(runtime, subjects)
    seeded = verification.run()
    output = (
        Path(__file__).resolve().parents[2] / "output" / "supabase-verification.json"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(
            {
                "verified_at": datetime.now(UTC).isoformat(),
                "environment": (
                    "Local HTTP API, development signed identities, "
                    "hosted Supabase REST database"
                ),
                "accounts": subjects,
                "supabase_url": runtime.supabase_url,
                "supabase_schema": runtime.supabase_schema,
                "sample_invoices": [data[1]["id"] for data in seeded],
                "checks": verification.checks,
                "public_access": "denied for table and RPC",
                "limitations": [
                    "Real OIDC login is not verified by this development-identity run."
                ],
            },
            indent=2,
        )
        + "\n"
    )
    print(
        f"PASS: {len(verification.checks)} HTTP checks, two isolated accounts, "
        "restart persistence and public access denial."
    )
    print(f"Evidence: {output}")


if __name__ == "__main__":
    main()
