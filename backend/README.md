# merces API

Backend implementation of the accepted v1 [Notion workflows](https://app.notion.com/p/3e0e619fcaef81ce90aed191bafb9283). No application frontend is needed to use or test it.

## Local development without hosted services

Copy `.env.example` to ignored `.env`, select `APP_MODE=development`, `AUTH_MODE=development`, `DATABASE_BACKEND=sqlite`, and set an absolute `DEV_DATABASE_PATH` ending in `.sqlite3`, a UUID `DEV_ACCOUNT_ID`, and a random `DEV_AUTH_SIGNING_KEY` of at least 32 bytes in `.env`. Leave `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, and `DATABASE_URL` empty/commented for SQLite. Quote paths containing spaces. Start the whole workspace with:

```powershell
uv run --env-file .env python -m workflows.frontend
```

This uses a persistent SQLite file and a local signed-token issuer. Every protected route still requires a valid bearer token; Vite obtains and renews it server-side using the issuer's service credential. Existing service validation and account filtering remain active. No PostgreSQL or hosted auth account is needed for this development mode. See [the frontend guide](../frontend/README.md).

## Supabase REST / provider integration

Use [the Supabase integration guide](SUPABASE.md) for environment setup, the
public-schema table inventory, two permanent development accounts, live HTTP
verification, access controls and atomic transaction semantics. No Supabase SDK
is used. All runtime data operations go through the REST Data API; `DATABASE_URL`
is needed only by the explicit migration command.

Production requires `APP_MODE=production`, `DATABASE_BACKEND=supabase-rest`,
`SUPABASE_URL` and a server-only `SUPABASE_SECRET_KEY`. Remove all `DEV_*` settings.
The existing direct PostgreSQL adapter remains available with
`DATABASE_BACKEND=postgresql` for local regression testing and existing consumers.
There is no automatic fallback between database backends.

Configure the OIDC settings in `.env.example` too. The [Casdoor/OIDC guide](AUTHENTICATION.md)
covers hosted login, backend code exchange, revocable sessions, CSRF and logout.
Explicit fake development mode retains its local signed-token issuer.

- Interactive requests: http://127.0.0.1:8000/docs
- Live contract: http://127.0.0.1:8000/openapi.json
- Contract export: [openapi.json](openapi.json); regenerate with `uv run python -m app.export_openapi`.
- Liveness: `GET /api/health` does not certify database/auth readiness.

## Operations

All operations below use `/api/v1` and require the authenticated session cookie.
Mutations also require the session CSRF header and trusted Origin. Explicit fake
development mode uses its local bearer-token gateway instead.

| Resource | Operations |
| --- | --- |
| /me | GET; PATCH display name. Account/settings are provisioned on first authenticated access. |
| /settings | GET; PATCH locale, timezone, formatting, template and preference metadata. |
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
| /drafts/{id}/finalization | GET with the original expected_revision query and Idempotency-Key header. Returns the issued invoice or null if no result is confirmed. This check never issues an invoice. |
| /invoices | GET filtered/paginated issued invoices. |
| /invoices/{id} | GET immutable content plus current payment state. No generic content PATCH/DELETE. |
| /invoices/{id}/mark-paid | POST {paid_date: YYYY-MM-DD}; user-declared state, not bank verification. |
| /invoices/{id}/mark-unpaid | POST; clears paid date. |
| /invoices/{id}/create-draft | POST with Idempotency-Key; 201 {draft_id}. |
| /invoices/{id}/pdf | GET on-demand PDF from historical invoice data. |
| /invoices/summary and /dashboard/summary | GET independent date-scoped totals/counts in INR. |
| /assets | POST raw PNG/JPEG bytes with purpose=logo or signature; returns owned metadata. |
| /assets/{id} | GET image; DELETE only if unused by a profile or issued invoice. |

The asset endpoints support the documented branding fields. Set Content-Type to image/png or image/jpeg, not multipart/form-data. Limits: 5 MiB and 4096 pixels per side. Images are re-encoded to remove metadata/animation. Remote image URLs and SVG are not accepted. Historical image references remain protected after current branding changes.

Client lists support status, search, sort, page and page_size. Invoice lists/history support from, to, payment_status, client_id, search, sort and pagination. Inspect OpenAPI for allowed sort values and bounds.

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

Draft responses include read-only `finalization_errors` from the same rules used by finalization. Review uses these field errors to disable issuance and link to billing setup or the relevant invoice fields. This check does not reserve a number or replace final validation: profiles and revisions can change before confirmation.

Use a new Idempotency-Key for each new finalize/copy intent. Same account/key/operation/resource/payload replays the original committed result. Changed commands conflict with IDEMPOTENCY_KEY_REUSED. Failed transactions reserve no key. Finalize replay preserves the original response; GET the invoice for its current payment state.

Copying an invoice creates an independent draft with historical reusable values as sparse overrides, today's issue date in the account timezone, the previous due-date interval and new line IDs. Restore an archived client before selecting it for a new draft.

## Calculation, tax and reporting policy

Quantities, rates and money are decimal strings; floats are rejected. Quantity supports 9 integer/6 fractional digits; unit rate supports 12 integer/4 fractional digits. Lines round half up to two decimals; subtotal sums rounded lines. Invoice-wide tax rounds once. Same-state domestic GST splits CGST/SGST, with SGST receiving the rounding remainder; another state uses IGST. Reverse-charge tax is disclosed but excluded from the amount payable to the issuer.

All amounts use INR with two decimal places. Currency selection and foreign tax modes are not supported. Summary dates filter invoice issue date, while paid/unpaid reflects current user-recorded state. Summaries default to month-to-date in the account timezone; invoice lists default to all dates. Services billed means line count, not a service catalog.

Unregistered invoices and a bounded domestic GST data/calculation mode are implemented. With GST disabled, finalization does not require a tax-profile record, GST registration, GSTIN or PAN. Optional saved PAN details are included in the historical snapshot. Enabled GST requires registered issuer particulars/GSTIN, rate, Indian addresses, place of supply and line SAC. PAN/GSTIN are format-checked, not government-verified or KYC-verified. This is not a tax-compliance certification. E-invoicing/IRN, export/SEZ subtypes, cess, statutory void/correction and other detailed compliance policies remain outside the accepted baseline and need separate decisions before relying on those use cases.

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
`uv run --env-file .env python -m workflows.run`. It needs only local
PostgreSQL and the development dependencies; a hosted auth account is not needed.

SQL integration tests are opt-in. Set `TEST_DATABASE_URL` in the shared ignored `.env` to a local PostgreSQL LOGIN/CREATEDB role (see `.env.example`). Each integration test creates/drops only its own randomly named merces_test_* database and applies real migrations. When the variable is absent, SQL-dependent tests explicitly skip; they do not select SQLite or establish PostgreSQL acceptance. A configured but unavailable database still fails.

Runtime Supabase REST does not require SQL connectivity. Apply initialization and subsequent SQL manually to the intended Supabase instance while automated migration execution is deferred. The migration command remains available: without `DATABASE_URL` it reports that no SQL ran and exits; with an explicit URL it executes the existing migrations. Startup never runs migrations automatically.

~~~powershell
uv run --env-file .env pytest -q --tb=short
uv run ruff check .
uv run ruff format --check .
uv lock --check
uv run python -m app.export_openapi
~~~

The current local test instance uses Ubuntu WSL PostgreSQL. Restart it with wsl -d Ubuntu -u root -- pg_ctlcluster 16 main start and keep a WSL terminal open while Windows tests run. If the IP changes, update .env using wsl -d Ubuntu -- hostname -I.

Tests use genuine SQL constraints/transactions/locks. Only the external identity issuer is substituted, through a local JWKS server and real signatures; production verification, mapping and logic run normally. Tests cover concurrent saves/issuance, forced storage failure after numbering, rollback/retry, ownership across all routes, snapshots, monetary examples, INR reporting, images and multi-page PDFs. The entire workflow also runs through a real Uvicorn HTTP socket. See [the workflow guide](workflows/README.md); coverage percentages are not acceptance evidence.

## Deployment

Coolify uses the repository Dockerfile with Base Directory `/`, Dockerfile
Location `/backend/Dockerfile`, and port `8000`. Docker COPY paths are relative to this repository-root build context. No Compose file is needed. Set variables
as runtime-only; do not expose credentials as build arguments. Use
`APP_MODE=staging` or `production`, Supabase and OIDC credentials from `.env.example`,
and the exact HTTPS Pages origin as `FRONTEND_URL`. The image defaults to two
supervised Uvicorn workers; `WEB_CONCURRENCY` changes the count. Let Coolify manage
the container restart policy and use `/api/health` for liveness.

Use a separate Supabase project and Casdoor application/organization for staging.
Apply the existing migrations to that project's database before enabling traffic;
`DATABASE_URL` is required only by the explicit migration command. No migration
runs automatically at build time or once per worker. Missing service configuration
stops the container before its supervisor starts; deployed modes refuse local
storage and development identities.

From the repository root, with a separate populated staging env file:

```powershell
docker build -f backend/Dockerfile -t merces-api:check .
python backend/scripts/check_image.py merces-api:check
docker run --rm --env-file PATH_TO_STAGING_ENV merces-api:check python -m app.migrate
docker run --rm --restart=no --env-file PATH_TO_STAGING_ENV -p 8000:8000 merces-api:check
```

The image smoke check uses dummy credentials and checks startup, auth guards,
worker replacement and rejection of missing database configuration. It makes no
claims about hosted database/provider connectivity. Run hosted integration tests
after staging is configured. Keep automatic staging and manual production deploys
in separate Coolify resources.
