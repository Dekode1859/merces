# Supabase database integration

The API uses ordinary HTTPS requests to `/rest/v1`, two business RPCs, and five
OIDC session RPCs. There is no Supabase SDK. Browser requests go through FastAPI;
real login uses the configured external OIDC provider.

## Configure and run

From `backend/`, copy `.env.example` to ignored `.env` (or another local
env file). Select `APP_MODE=development`, `AUTH_MODE=development`, and
`DATABASE_BACKEND=supabase-rest`; leave `DEV_DATABASE_PATH` commented. Enable
the development identity entries and populate:

- `SUPABASE_URL`: project HTTPS origin, without `/rest/v1`.
- `SUPABASE_SECRET_KEY`: backend-only `sb_secret_…` key or legacy service-role JWT
  (`SERVICE_ROLE_KEY` on self-hosted Supabase). Never use a `VITE_` name or anon key.
- `SUPABASE_SCHEMA`: the application schema for REST, direct PostgreSQL, sessions,
  and initialization. Defined centrally in `app/supabase_config.py`; default `merces`.
- `SUPABASE_PUBLISHABLE_KEY`: used by the verification workflow to test denied
  direct public access; the API runtime does not need it.
- `DATABASE_URL`: direct PostgreSQL or SQL/session-pooler connection for migrations only,
  including the real password (percent-encode reserved URL characters) and
  `sslmode=require`. Runtime database operations do not use this connection.
- `DEV_AUTH_SIGNING_KEY`: a random local secret of at least 32 bytes.
- `DEV_ACCOUNT_ID` and `DEV_SECOND_ACCOUNT_ID`: different permanent UUIDs. Keep
  these unchanged to return to the same two workspaces across restarts.

Keep the Data API enabled and expose the selected application schema on either
cloud or self-hosted Supabase. Apply checked-in schema changes once:

```powershell
uv run --env-file .env python -m app.migrate
uv run --env-file .env python -m workflows.supabase
```

## Self-hosted setup

Copy `.env.selfhosted.example` to ignored `.env.selfhosted.local` and fill in the
HTTPS API origin, service-role JWT, anon JWT, a random development signing key,
and a direct SQL connection for provisioning. No SQL pooler is required. The REST
origin stays the same for multiple applications; schema selection uses
`Accept-Profile` for reads and `Content-Profile` for writes/RPCs.

Add `merces` to the REST service's effective `PGRST_DB_SCHEMAS`, preserving the
existing entries and their order. Some stack templates forward a singular
`PGRST_DB_SCHEMA` variable into that setting; update the source your stack uses.
Recreate/reload that service after changing its configuration. On cloud, add
the schema to the Data API's exposed schemas. Provisioning emits a schema-cache
reload notification but does not change the server's exposed-schema list.

From `backend/`:

```powershell
uv run --env-file .env.selfhosted.local python -m app.migrate
uv run --env-file .env.selfhosted.local python -m workflows.supabase
```

The first command provisions an empty custom schema atomically, with 14 tables,
seven RPCs, RLS, service-role grants, and its own denied migration ledger. It
does not move cloud data or touch other schemas. A populated custom schema
with conflicting objects fails and rolls back atomically. Rerunning checks checksums and applies
only pending migrations. If SQL is reachable only on the server, run this same
command there with an internal direct SQL URL or connect through a tunnel.
`DATABASE_URL` may be empty for normal REST operation afterward.

The second command first confirms privileged table access and availability of
all seven RPCs, then requires SQL permission denial for anonymous table/RPC
requests before it seeds anything. Gateway authentication failures do not count
as permission verification. Evidence includes the target origin and schema.
It populates synthetic development accounts, not the accounts created by OIDC.
To use real login, copy the general `.env.example`, supply the same Supabase
values with `SUPABASE_SCHEMA=merces`, configure OIDC, and omit development
identity settings. Existing OIDC credentials do not change for a database switch.

Use `merces_staging` for staging if it shares this instance with production.
Schemas separate objects and data, but a shared service-role key can access any
schema for which it has grants. Mantis can remain in its current schema.
Direct PostgreSQL operations set their transaction search path exclusively to
the configured schema. REST requests select it through profile headers. Neither
path searches the public schema.

### Maintaining schema changes

Initialization uses the single migration in `supabase/migrations/`. It creates
all application objects directly in the selected schema. There are no historical
schema moves or separate cloud/self-hosted initialization paths.
Create subsequent migrations with the Supabase CLI and qualify application
objects with `{{schema}}`, which the runner replaces with a validated, quoted
identifier. Applied migration checksums are enforced.

### Switching between cloud and self-hosted Supabase

Keep separate ignored environment files for each instance. Change `SUPABASE_URL`,
`SUPABASE_SECRET_KEY`, and `SUPABASE_PUBLISHABLE_KEY`; keep `SUPABASE_SCHEMA=merces`
and the development identity settings consistent. Provision and expose that schema
on each instance before running the same workflow:

```powershell
uv run --env-file .env.self python -m workflows.supabase
uv run --env-file .env.cloud-test.local python -m workflows.supabase
```

Both use the same application code. `DATABASE_URL` can be omitted from these test
files. Switching targets selects that instance's data; it does not copy records
between databases. The workflow evidence records the target origin and schema.

On cloud, schema exposure can also be configured through the `authenticator`
role's `pgrst.db_schemas` setting followed by PostgREST configuration/schema reloads.
That role setting overrides the dashboard's exposed-schema configuration until
reset. Preserve the existing exposure list when adding an application schema.

The second command uses a real local HTTP API and the hosted Supabase REST API.
It seeds two synthetic workspaces with different profiles, clients
and INR invoice amounts (A: 101; B: 202). It tests client/draft creation,
updates and deletion, archive/restore, revision conflicts, finalization, invoice
copying, payments, PDF export, assets, reports, cross-account access attempts and
state after recreating the API. It checks direct public table/RPC access is denied.
The permanent sample invoices and clients remain available for browser inspection;
temporary records created by a successful verification run are deleted. Repeated
runs reuse the sample invoices. Existing nonempty issuer profiles are preserved.
A failed run can leave temporary test records; it never clears application data.

Evidence is written to `output/supabase-verification.json` only after all checks
pass. It contains synthetic record IDs and results, with no tokens or keys.

Open both development workspaces in separate terminals, from `backend/`:

```powershell
uv run --env-file .env python -m workflows.frontend --account primary --port 5173
uv run --env-file .env python -m workflows.frontend --account secondary --port 5174
```

Visit `http://127.0.0.1:5173` for A and `http://127.0.0.1:5174` for B. Development
login/OTP forms accept blank values. Each Vite process obtains signed tokens for
its configured identity on the server; form email/password values do not select
an account. Only the loopback development launcher enables this flow. Nothing is
deployed by these commands.

## Tables and ownership

Application tables, session tables, functions, and the migration ledger all live
in `SUPABASE_SCHEMA` (default `merces`). The ledger is
`<schema>.merces_schema_migrations` and is denied to API roles.

| Table | Ownership / purpose |
| --- | --- |
| `accounts` | Stable ID; unique identity issuer/subject; optimistic transaction revision. |
| `settings_profiles` | One per account; locale and preferences. |
| `issuer_profiles` | One per account; issuer/contact/payment/branding data. |
| `tax_profiles` | Account-owned, one per owned issuer; tax defaults. |
| `clients` | Account-owned; archive state and reusable client data. |
| `draft_invoices` | Account-owned; owned issuer/client references and saved revision. |
| `draft_invoice_line_items` | Account-owned, ordered children of an owned draft; cascade on deletion. |
| `invoice_sequences` | Account-owned counter per owned issuer and financial year. |
| `invoices` | Account-owned; immutable invoice facts and separate payment state. |
| `invoice_line_items` | Account-owned, ordered immutable children of an owned invoice. |
| `idempotency_keys` | Account/key pair with command fingerprint and committed response. |
| `assets` | Account-owned image bytes, dimensions and purpose. |

Every user-data table uses `account_id` referencing `accounts.id`. Child tables
also have composite ownership foreign keys. INR is intrinsic: currency settings,
inputs, filters, stored currency columns and multi-currency buckets have been
removed. New finalized invoice JSON records carry an immutable `currency: "INR"`
marker; older INR invoices receive that value in their API representation. This
keeps the denomination explicit for future currency expansion without enabling
currency selection, mixed-currency reports, or foreign tax modes today.
Summaries expose flat billed/paid/unpaid amounts. Unregistered/no-tax and
domestic GST flows remain supported; no foreign tax modes are implemented.
JSON validation, decimal amounts and invoice snapshots remain enforced. Deleting a client with invoice history is
rejected; deleting an unused client clears its reference from drafts. Issued
invoices have no generic edit/delete operation.

For a newly provisioned development identity, the account ID equals the permanent
`DEV_ACCOUNT_ID` UUID. Future verified provider identities continue to map by
issuer/subject to a distinct stable account UUID; they do not automatically become
these development accounts. Development data is not automatically linked to real identities.

## Access and atomicity

All application tables have RLS enabled. `PUBLIC`, `anon` and `authenticated` have
no application table privileges or execution grants on the seven backend RPCs.
Only the server service role receives the required table and function grants.
Objects outside the selected schema are untouched.

The server secret key **bypasses RLS**. Current user isolation is enforced by
verified FastAPI identities, account-scoped reads/writes, owned parent lookups and
composite foreign keys. The local development JWT is never forwarded to Supabase.
These tests verify application tenancy and denied direct browser access; they do
not claim to verify per-user `auth.uid()` policies or provider sessions. See
[Supabase API key guidance](https://supabase.com/docs/guides/getting-started/api-keys).

`merces_resolve_account` provisions an account/settings atomically.
`merces_commit_records` accepts a finite set of record mutations, never arbitrary
SQL. Both are `SECURITY INVOKER`, have an empty search path, and are callable only
by the backend role. Business operations stage writes until validation succeeds;
one RPC commits them together. An account revision check rejects changes based
on inconsistent reads. Finalization retries only confirmed concurrent-change
conflicts, rebuilding all inputs; it never retries an ambiguous network failure.
Other concurrent account changes return `409 CONCURRENT_ACCOUNT_CHANGE` so the
caller can reload. Draft saves retain their explicit revision check.

Number allocation, invoice/line creation, draft retirement and idempotency results
commit or roll back together. Replaying the same account/key/command returns its
original response, including when simultaneous requests race. Changed commands
conflict. Database errors return an explicit 503 with remote SQL/credentials
redacted; there is no SQLite fallback. Collection reads follow every REST page,
including when Supabase's configured row limit is smaller than the request.

Lists and reports currently read account-scoped records and calculate metrics in
Python. Correctness is verified beyond a server row cap; large-workspace query
performance has not been load-tested.

## Local regression checks

The existing PostgreSQL suite still runs without Supabase:

```powershell
uv run --env-file .env pytest -q --tb=short
```

Run the same API tests through a native [PostgREST release](https://github.com/PostgREST/postgrest/releases),
against disposable local PostgreSQL databases:

```powershell
$env:TEST_POSTGREST_BINARY='C:/path/to/postgrest.exe'
uv run --env-file .env pytest -q --data-backend rest --tb=short
```

`TEST_DATABASE_URL` must be a local PostgreSQL connection with CREATEDB privileges.
Schema permission integration tests also require local NOLOGIN roles `anon`,
`authenticated`, and `service_role` (the latter with BYPASSRLS), with membership
granted to the test runner so native PostgREST can switch roles. Have a local
PostgreSQL administrator create these test roles; never use a production server.
These tests create/remove only their own randomly named databases and launch
PostgREST on loopback; no hosted keys are used. PostgREST must have its native
libpq dependencies installed. The test server deliberately caps responses at two
rows to expose pagination defects. REST-specific storage tests skip explicitly
in the PostgreSQL-only run.

For hosted provider mode, use `.env.example` with `APP_MODE=production`, remove
all `DEV_*` settings and configure OIDC. See [Casdoor login and sessions](AUTHENTICATION.md).

## Caching and connection reuse

The server uses a shared, bounded HTTP connection pool for Supabase REST requests
(20 connections, 10 keep-alive connections). SQL connection pooling is unrelated
to runtime reads; SQL remains migration-only in REST mode. Repeated record reads within one
business transaction are memoized, and exact counts avoid an extra empty-page
request while preserving correctness under Supabase row caps.

Successful JSON GET responses are cached in bounded process memory for 60 seconds,
keyed by verified internal account, current database revision, path and query.
Every cache hit still verifies the credential and checks the database revision.
A committed REST write advances that revision, invalidating old entries even in
another API worker. Errors, assets, PDFs and responses setting cookies are not
cached. No cache can bypass ownership checks. Out-of-band administrative SQL must
advance `accounts.data_revision` if it modifies user data while serving traffic.

The browser keeps a bounded, account-scoped in-memory query cache for 60 seconds
and deduplicates concurrent reads. Mutations invalidate it before and after the
request, including ambiguous failures. Logout, account changes and 401/403 responses
clear it; prior in-flight responses cannot populate a later session. Private views
wait for verified account bootstrap and remount when the account changes. Data is
not persisted by the query cache. The targeted invoice recovery exception is
described in the [authentication guide](AUTHENTICATION.md). All
business API responses use `Cache-Control: private, no-store`.

Other clients' edits can remain in a browser's memory cache for up to 60 seconds;
reload clears that browser cache. The server cache checks the revision on every
request. There is no live-update subscription or offline replica.

The [Casdoor guide](AUTHENTICATION.md) documents login, CSRF and revocable sessions.
Cache timings from a hosted test run
are saved in `output/cache-timings.json`; they are observations, not a load-test SLA.
