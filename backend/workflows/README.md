# API workflow walkthrough

This is a repeatable functional walkthrough over a real local HTTP socket. It is
separate from the regression suite in `tests/`. Requirements come from the
[Notion project, Gates 3–5](https://app.notion.com/p/3e0e619fcaef81ce90aed191bafb9283),
especially the REST endpoint behavior contract. No frontend or hosted user account
is needed.

## Run after pytest

From `backend/`, configure the existing ignored `.env.test` using
`.env.test.example`. `TEST_DATABASE_URL` must reference a local PostgreSQL test
role with CREATEDB permission. No production database is needed. Use the existing
backend README's WSL PostgreSQL startup instructions if necessary.

```powershell
uv sync --locked
uv run --env-file .env.test pytest -q --tb=short
if ($LASTEXITCODE -eq 0) {
    uv run --env-file .env.test python -m workflows.run
}
```

The runner creates, migrates and removes its own randomly named
`merces_workflow_*` database. It starts Uvicorn and a local identity issuer with
RSA-signed tokens and HTTP JWKS discovery. The application's normal signature
verification, account mapping, repositories and PostgreSQL transactions run;
there are no application dependency overrides or in-memory persistence substitutes.
Each invoice scenario uses a fresh account so its result does not depend on a
previous scenario passing. A second account exercises ownership rules.

Exit code 0 means every recorded check passed and every published business
operation had a successful request. Exit code 1 means a scenario failed or an
operation was not exercised. A scenario stops at its first failed check, records
the failure and allows independent scenarios to continue. Startup/infrastructure
failures stop the run. No skips are counted as passes.

## Dataset and expected outcomes

`dataset.json` contains synthetic profiles, request inputs and independently
worked expected amounts. Decimal values are strings. It is copied into each run's
evidence directory. The long invoice expands the explicit `repeat_line` recipe
into 90 ordered lines; all other requests are ordinary API payloads.

| Dataset case | Expected subtotal | Expected tax | Expected payable | Special acceptance |
| --- | ---: | ---: | ---: | --- |
| Simple service | INR 1000.00 | 0.00 | 1000.00 | One line, no tax |
| Multiple services | INR 420.97 | 0.00 | 420.97 | Replace temporary saved lines; preserve order |
| Hourly billing | INR 154.33 | 0.00 | 154.33 | Fractional hours, decimal rates, half-up rounding |
| Tax enabled | INR 1000.00 | 180.00 | 1180.00 | Profile defaults; missing SAC/place blocks; CGST/SGST 90.00 each |
| Incomplete draft | INR 75.00 after repair | 0.00 | 75.00 | Begin before setup; fail without partial invoice/number; save setup, repair, retry |
| Profile override | INR 250.00 | 0.00 | 250.00 | Override email/city; refresh phone; master email remains independent |
| Long invoice | INR 1110.60 | 0.00 | 1110.60 | 90 descriptions, escaped markup, pagination, repeated table headings |
| Historical invoice | INR 500.00 | 0.00 | 500.00 | FY 2024-25; later issuer/client/tax/payment profile edits preserve JSON and PDF facts |
| Interstate GST | INR 100.00 | 18.00 | 118.00 | IGST rather than CGST/SGST |
| Reverse charge | INR 100.00 | 18.00 disclosed | 100.00 | Tax excluded from supplier payable |

The additional contract scenario verifies unauthenticated rejection on every
published business operation, forbidden caller-owned totals/account IDs, decimal
and calendar-date validation, invalid date ranges, asset access/deletion, and an
account with multiple INR invoices and independently checked summed amounts.

## Order of an invoice exercise

1. Read/update account/settings. Save issuer and tax profiles and a client with
   their own requests. The incomplete case deliberately saves its draft first.
2. Create/reopen the draft. For multiple services, replace the entire saved line
   collection. For tax cases, observe inherited tax defaults, attempt incomplete
   issuance, then supply missing invoice-level tax details and SAC.
3. PATCH the draft using its current `expected_revision`; reopen it. A notes-only
   save must retain line IDs. Reject a stale PATCH and stale finalize, preserving
   the acknowledged saved state. Verify provisional amounts against the dataset.
4. Finalize the latest **saved** revision with `Idempotency-Key`. A retry must
   return the identical invoice result. Changed payload with that key conflicts;
   another key cannot issue the same retired draft. Reject post-finalize edits
   and deletion. Check invoice count, number, FY, lines and final amounts.
5. Read the invoice, save its exact returned JSON, export PDF, verify text/pages,
   and select the bundled template explicitly. Unknown templates must fail.
   Historical master edits must change neither invoice JSON nor rendered facts.
6. Mark paid with a chosen date; inspect invoice/history/list/metrics/summaries.
   Finalize replay must still return its original result. Mark unpaid and verify
   the invoice returns to its original representation.
7. Copy with another stable key. Retry creates no extra draft. Verify historical
   client facts, independent line IDs, today's date and retained due interval.
   Delete the copy. Guard deletion of a client with history. Archive/restore and
   verify historical invoice preservation. Delete an unused client and reopen its
   orphaned draft before discarding it.
8. Attempt reads/writes/actions/references as another account. Expect inaccessible
   resource responses and empty lists, never another account's data.

These actions exercise all 36 business operations, but operation coverage alone
does not prove all behavior. Concurrent issuance/saves and injected storage
rollback belong to the existing regression suite. PDF export failure/retry is
also explicitly exercised in `tests/test_pdf_export.py`.

## Template choice

The initial template is the existing ReportLab A4 layout, `standard-v1`, version
1. Keeping that implementation avoids adding a browser or HTML rendering engine
just for this walkthrough. It has party blocks, service lines, tax components,
totals, payment details, notes, branding and page footers.

Bundled metadata and selection live in `app/invoices/pdf.py`; layout code lives
in `app/invoices/templates/standard_v1.py`. Without a query parameter, export uses
the invoice's saved template ID and version. `GET /invoices/{id}/pdf?template_id=standard-v1`
chooses the latest bundled version of that template for this export only. It
does not alter the invoice snapshot, totals or stored template metadata. A new
layout is another renderer registered there; an HTML implementation can satisfy
the same interface later. Unknown IDs fail explicitly. No filesystem paths,
remote templates, template CRUD, marketplace or database template storage exists.
Only one design is available now, so visually different template swapping is
not yet demonstrable.

## Review the evidence

Runs go to `output/workflow/<UTC timestamp>/` at the repository root. `--output`
can select a new directory; existing directories are never overwritten.

- `report.md` / `report.json`: scenario results, failures, check counts and
  operations not exercised successfully.
- `requests.jsonl`: ordered requests, expected/actual statuses and returned bodies.
  Tokens and connection strings are omitted. Binary responses include hashes.
- `checks.jsonl`: each behavioral expectation and its result.
- `*.invoice.json`: exact immutable invoice representations returned by finalize.
- `*.pdf`: eleven scenario PDFs plus the historical export after profile changes.
- `dataset.json`: exact dataset used for that run.

Open the PDFs and inspect the first/middle/last pages of the long invoice, wrapping,
headers, tax labels, totals and payment details. Automated PDF text extraction
does not establish visual quality; record that review separately. Local results
do not verify hosted auth, deployment, tax-law compliance or complex-script fonts.


## Same workflow with the local development adapters

`uv run python -m workflows.run --storage local-sqlite` runs the same dataset and
public HTTP operations against SQLite and a signed local JWT issuer. This explicit
test option creates/removes an isolated temporary file; it never uses the interactive
development workspace or a production database. The evidence identifies the selected
storage/auth environment. PostgreSQL checks above remain independent integration evidence.
# OIDC browser workflow

For the hosted Casdoor preview, use `.env.oidc.example` and follow
[authentication setup](../AUTHENTICATION.md). For isolated browser tests, run
`uv run python -m workflows.oidc_browser` and target port 5187 with
`MERCES_OIDC_TEST=1`. Its loopback identity provider is test-only and never used
by the application deployment.
