# merces API

Backend implementation of the accepted v1 [Notion workflows](https://app.notion.com/p/3e0e619fcaef81ce90aed191bafb9283). No application frontend is needed to use or test it.

## Local development without hosted services

Set `APP_MODE=development`, an absolute `DEV_DATABASE_PATH` ending in `.sqlite3`, a UUID `DEV_ACCOUNT_ID`, and a random `DEV_AUTH_SIGNING_KEY` of at least 32 bytes in the ignored `.env.development.local` (see `.env.development.example`). Quote paths containing spaces. Start the whole workspace with:

```powershell
uv run --env-file .env.development.local python -m workflows.frontend
```

This uses a persistent SQLite file and a local signed-token issuer. Every protected route still requires a valid bearer token; Vite obtains and renews it server-side using the issuer's service credential. Existing service validation and account filtering remain active. No PostgreSQL or hosted auth account is needed for this development mode. See [the frontend guide](../frontend/README.md).

Production requires explicit `APP_MODE=production`, `DATABASE_URL` and `SUPABASE_URL`, rejects `DEV_*` settings, and never selects local storage/authentication. Missing mode or required configuration prevents startup rather than creating defaults.

## PostgreSQL / provider integration

Prerequisites: Python 3.13, uv, PostgreSQL 16+, and a Supabase Auth project for real-user sessions. From backend/:

~~~powershell
uv sync --locked
Copy-Item .env.example .env
# Configure DATABASE_URL, SUPABASE_URL and ALLOWED_ORIGINS.
uv run --env-file .env python -m app.migrate
uv run uvicorn app.main:app --reload --env-file .env --host 127.0.0.1 --port 8000
~~~

Start with an empty development database. Migrations apply transactionally, record checksums in a private schema, and do nothing on a second run. Never edit applied migrations. If you previously applied SQL manually using the earlier scaffold instructions, apply only the missing migration manually to that database: the runner expects its own history. Do not run development commands against production data.

The migration role needs DDL privileges; the runtime role needs access to the private invoicing schema. Tables are not exposed through Supabase's table API. Use TLS for hosted PostgreSQL and HTTPS for the hosted API.

- Interactive requests: http://127.0.0.1:8000/docs
- Live contract: http://127.0.0.1:8000/openapi.json
- Contract export: [openapi.json](openapi.json); regenerate with uv run python -m app.export_openapi.
- Liveness: GET /api/health on a configured application. It is public and does not certify database/auth readiness.

SUPABASE_URL is the project origin. Configure asymmetric Auth signing keys (RS256/ES256). The API verifies signatures through JWKS, exact issuer, authenticated audience/role, expiry and UUID subject. Signup, signin, credentials and refresh remain Supabase responsibilities. No custom session issuer exists. Provider subjects map to distinct stable internal account UUIDs.

## Operations

All operations below use /api/v1 and require Authorization: Bearer followed by a user access token.

| Resource | Operations |
| --- | --- |
| /me | GET; PATCH display name. Account/settings are provisioned on first authenticated access. |
| /settings | GET; PATCH locale, currency, timezone, formatting, template and preference metadata. |
| /issuer-profile | GET; PUT create/replace; PATCH selected fields. One per account. |
| /tax-profile | GET; PUT create/replace; PATCH. Requires an issuer profile. |
| /clients | POST; GET filtered/paginated list with metrics. |
| /clients/{id} | GET details/metrics; PATCH; DELETE only without issued invoice history. |
| /clients/{id}/archive and /restore | POST explicit state changes; invoice history remains unchanged. |
| /clients/{id}/invoices | GET filtered/paginated history. |
| /clients/summary | GET active, archived and served client counts. |
| /drafts | POST incomplete/populated draft; GET paginated drafts. |
| /drafts/{id} | GET resolved draft; PATCH revision-checked autosave; DELETE unissued draft. |
| /drafts/{id}/finalize | POST saved expected_revision with Idempotency-Key; 201 {invoice_id, invoice}. |
| /invoices | GET filtered/paginated issued invoices. |
| /invoices/{id} | GET immutable content plus current payment state. No generic content PATCH/DELETE. |
| /invoices/{id}/mark-paid | POST {paid_date: YYYY-MM-DD}; user-declared state, not bank verification. |
| /invoices/{id}/mark-unpaid | POST; clears paid date. |
| /invoices/{id}/create-draft | POST with Idempotency-Key; 201 {draft_id}. |
| /invoices/{id}/pdf | GET on-demand PDF from historical invoice data. |
| /invoices/summary and /dashboard/summary | GET independent date-scoped totals/counts grouped by currency. |
| /assets | POST raw PNG/JPEG bytes with purpose=logo or signature; returns owned metadata. |
| /assets/{id} | GET image; DELETE only if unused by a profile or issued invoice. |

The asset endpoints support the documented branding fields. Set Content-Type to image/png or image/jpeg, not multipart/form-data. Limits: 5 MiB and 4096 pixels per side. Images are re-encoded to remove metadata/animation. Remote image URLs and SVG are not accepted. Historical image references remain protected after current branding changes.

Client lists support status, search, sort, page and page_size. Invoice lists/history support from, to, payment_status, client_id, currency, search, sort and pagination. Inspect OpenAPI for allowed sort values and bounds.

## Write semantics and workflow rules

PUT replaces a singleton; omitted values reset to defaults. PATCH preserves omitted top-level fields; a supplied nested object replaces that entire object. Null clears nullable fields and is rejected for non-nullable fields. Unknown fields and caller-supplied account IDs, numbers, totals and snapshots are rejected. Calendar dates must use YYYY-MM-DD, not timestamps.

Profile/client writes commit independently of an invoice. Incomplete profiles/drafts are saveable. Deleting an unused client clears its reference from unissued drafts. Draft deletion is permanent. Retired finalized drafts reject further edits/deletion with DRAFT_FINALIZED.

Draft PATCH and finalize require expected_revision. Stale saves return 409 STALE_DRAFT_REVISION. Callers keep their local edits, GET the current draft, and resolve/merge before retrying. Submitting line_items replaces the ordered collection atomically; notes-only edits preserve line IDs. Decimal quantities work in both quantity/hours modes; automatic UI switching is not a backend rule.

Overrides are sparse leaf paths:
~~~json
{"overrides":{"client.contact.email":"alternate@example.com","client.billing_address.city":"Mumbai"}}
~~~

GET refreshes current issuer/client data, then applies overrides. Missing references remain unresolved without discarding valid overrides, so deleting an unissued client does not make the draft unreadable. Finalization requires saved parties. Invoice-only edits never update master profiles. Tax defaults refresh from the tax profile until an explicit draft tax object is supplied. Finalization snapshots the resolved facts and calculated results.

Finalization validates the saved revision, calculates totals, increments the issuer/year counter, persists immutable invoice/lines and the idempotent result, and retires the draft in one transaction. Failed validation/storage consumes no number and leaves no partial invoice. Numbers display 001, 002, ... 1000; the default series has no prefix and a 16-digit limit. Both GST and non-GST use the Indian April-March financial year.

Use a new Idempotency-Key for each new finalize/copy intent. Same account/key/operation/resource/payload replays the original committed result. Changed commands conflict with IDEMPOTENCY_KEY_REUSED. Failed transactions reserve no key. Finalize replay preserves the original response; GET the invoice for its current payment state.

Copying an invoice creates an independent draft with historical reusable values as sparse overrides, today's issue date in the account timezone, the previous due-date interval and new line IDs. Restore an archived client before selecting it for a new draft.

## Calculation, tax and reporting policy

Quantities, rates and money are decimal strings; floats are rejected. Quantity supports 9 integer/6 fractional digits; unit rate supports 12 integer/4 fractional digits. Lines round half up to two decimals; subtotal sums rounded lines. Invoice-wide tax rounds once. Same-state domestic GST splits CGST/SGST, with SGST receiving the rounding remainder; another state uses IGST. Reverse-charge tax is disclosed but excluded from the amount payable to the issuer.

The initial two-decimal currencies are INR, USD, EUR, GBP, AUD, CAD and SGD. No currency conversion or mixed-currency total is produced. Summary dates filter invoice issue date, while paid/unpaid reflects current user-recorded state. Summaries default to month-to-date in the account timezone; invoice lists default to all dates. Services billed means line count, not a service catalog.

Unregistered invoices and a bounded domestic GST data/calculation mode are implemented. Enabled GST requires registered issuer particulars/GSTIN, rate, Indian addresses, place of supply and line SAC. PAN/GSTIN are format-checked, not government-verified. This is not a tax-compliance certification. E-invoicing/IRN, export/SEZ subtypes, cess, statutory void/correction and other detailed compliance policies remain outside the accepted baseline and need separate decisions before relying on those use cases.

The standard-v1/version-1 PDF renderer embeds branding, wraps text, repeats headings and paginates. It reads immutable invoice facts; PDFs are not stored. Failed export leaves the invoice unchanged. Data/visual equivalence is intended; byte-for-byte determinism is not promised. Latin typography was verified; complex-script shaping has not been validated.

Retention settings are metadata: there is no scheduled/request-triggered cleanup. Revisions, service catalogs, secondary parties, advanced template customization, payment gateways and offline sync remain deferred in Notion. The named companion invoicing-openapi-v1.json attachment was not exposed by the fetched page; this implementation follows the published prose/baseline schemas and the refinements documented here.

## API-only walkthrough

Obtain an existing Supabase user's session directly from the provider. Supply SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, TEST_USER_EMAIL and TEST_USER_PASSWORD in your shell; never commit them.

~~~powershell
$session = Invoke-RestMethod -Method Post -Uri "$env:SUPABASE_URL/auth/v1/token?grant_type=password" -ContentType 'application/json' -Headers @{ apikey = $env:SUPABASE_PUBLISHABLE_KEY } -Body (@{ email = $env:TEST_USER_EMAIL; password = $env:TEST_USER_PASSWORD } | ConvertTo-Json)
$headers = @{ Authorization = "Bearer $($session.access_token)" }
$api = 'http://127.0.0.1:8000/api/v1'
Invoke-RestMethod "$api/me" -Headers $headers
Invoke-RestMethod -Method Put "$api/issuer-profile" -Headers $headers -ContentType 'application/json' -Body '{"display_name":"Example Consulting","billing_address":{"line1":"12 Road","city":"Delhi","country":"IN"}}'
Invoke-RestMethod -Method Put "$api/tax-profile" -Headers $headers -ContentType 'application/json' -Body '{}'
$client = Invoke-RestMethod -Method Post "$api/clients" -Headers $headers -ContentType 'application/json' -Body '{"display_name":"Acme","billing_address":{"line1":"8 Road","city":"Delhi","country":"IN"}}'
$body = @{ client_id = $client.id; line_items = @(@{ description = 'Consultation'; billing_mode = 'hours'; quantity_value = '1.5'; unit_rate = '1000.10' }) } | ConvertTo-Json -Depth 5
$draft = Invoke-RestMethod -Method Post "$api/drafts" -Headers $headers -ContentType 'application/json' -Body $body
$commandHeaders = $headers.Clone()
$commandHeaders['Idempotency-Key'] = [guid]::NewGuid().ToString()
$result = Invoke-RestMethod -Method Post "$api/drafts/$($draft.id)/finalize" -Headers $commandHeaders -ContentType 'application/json' -Body (@{ expected_revision = $draft.revision } | ConvertTo-Json)
Invoke-WebRequest "$api/invoices/$($result.invoice_id)/pdf" -Headers $headers -OutFile 'invoice.pdf'
Invoke-RestMethod -Method Post "$api/invoices/$($result.invoice_id)/mark-paid" -Headers $headers -ContentType 'application/json' -Body (@{ paid_date = (Get-Date -Format 'yyyy-MM-dd') } | ConvertTo-Json)
Invoke-RestMethod "$api/dashboard/summary" -Headers $headers
~~~

Alternatively authorize requests at /docs or import /openapi.json into an HTTP client. No product UI is required.

## Errors

Body: {code, message, errors?: [{path, code, message}]}. Statuses: 400 malformed JSON; 401 invalid/missing bearer token; 404 missing/inaccessible resource; 409 state/revision/idempotency conflict; 413 oversized asset; 422 field/business validation; 503 unavailable database/auth/export. Authentication failures include WWW-Authenticate: Bearer. Finalization blockers identify fields; rejected writes preserve previously saved data.

## Tests and verification

For the separate dataset-driven HTTP walkthrough and reviewable PDF evidence,
see [the workflow guide](workflows/README.md). Run it after pytest with
`uv run --env-file .env.test python -m workflows.run`. It needs only local
PostgreSQL and the development dependencies; a hosted auth account is not needed.

Configure a local PostgreSQL LOGIN/CREATEDB role in the ignored .env.test (see .env.test.example). Each integration test creates/drops only its own randomly named merces_test_* database and applies real migrations. Missing configuration fails explicitly, with no skipped persistence checks or in-memory fallback.

~~~powershell
uv run --env-file .env.test pytest -q --tb=short
uv run ruff check .
uv run ruff format --check .
uv lock --check
uv run python -m app.export_openapi
~~~

The current local test instance uses Ubuntu WSL PostgreSQL. Restart it with wsl -d Ubuntu -u root -- pg_ctlcluster 16 main start and keep a WSL terminal open while Windows tests run. If the IP changes, update .env.test using wsl -d Ubuntu -- hostname -I.

Tests use genuine SQL constraints/transactions/locks. Only the external identity issuer is substituted, through a local JWKS server and real signatures; production verification, mapping and logic run normally. Tests cover concurrent saves/issuance, forced storage failure after numbering, rollback/retry, ownership across all routes, snapshots, monetary examples, currency-separated reporting, images and multi-page PDFs. The entire workflow also runs through a real Uvicorn HTTP socket. See [the workflow guide](workflows/README.md); coverage percentages are not acceptance evidence.

## Deployment

A non-root Dockerfile installs locked runtime dependencies and excludes secrets from the build context.

~~~powershell
docker build -t merces-api .
docker run --rm --env-file .env merces-api python -m app.migrate
docker run --rm --env-file .env -p 8000:8000 merces-api
~~~

Run migrations as a release step, then the API behind HTTPS with an exact frontend origin. No API host has been selected/provisioned. A container build and hosted Supabase signup/session lifecycle have not been verified. The connector requires reauthentication. Local PostgreSQL/HTTP/PDF checks are distinct from hosted verification.
