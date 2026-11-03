# Supabase database integration

The API uses ordinary HTTPS requests to `/rest/v1` and two PostgREST RPCs. There
is no Supabase SDK. Browser requests still go through FastAPI. Provider login and
refresh integration remain a separate phase.

## Configure and run

From `backend/`, copy `.env.example` to ignored `.env` (or another local
env file). Select `APP_MODE=development`, `AUTH_MODE=development`, and
`DATABASE_BACKEND=supabase-rest`; leave `DEV_DATABASE_PATH` commented. Enable
the development identity entries and populate:

- `SUPABASE_URL`: project HTTPS origin, without `/rest/v1`.
- `SUPABASE_SECRET_KEY`: backend-only `sb_secret_…` key. Never use a `VITE_` name.
- `SUPABASE_PUBLISHABLE_KEY`: used by the verification workflow to test denied
  direct public access; the API runtime does not need it.
- `DATABASE_URL`: Supabase SQL/session-pooler connection for migrations only,
  including the real password (percent-encode reserved URL characters) and
  `sslmode=require`. Runtime database operations do not use this connection.
- `DEV_AUTH_SIGNING_KEY`: a random local secret of at least 32 bytes.
- `DEV_ACCOUNT_ID` and `DEV_SECOND_ACCOUNT_ID`: different permanent UUIDs. Keep
  these unchanged to return to the same two workspaces across restarts.

Keep the Data API enabled with its standard `public` exposed schema. No extra
schema configuration is required. Apply checked-in schema changes once:

```powershell
uv run --env-file .env python -m app.migrate
uv run --env-file .env python -m workflows.supabase
```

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

Application tables live in `public`. Historical migrations first created a private
`invoicing` schema; the new migration moves its tables to `public` and removes the
empty old schema. It does not edit historical migration files or unrelated public
objects. The migration ledger is `public.merces_schema_migrations` and is denied
to API roles.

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
removed. Summaries expose flat billed/paid/unpaid amounts. Unregistered/no-tax and
domestic GST flows remain supported; no foreign tax modes are implemented.
The migration rejects unresolved non-INR issued invoices rather than relabeling
financial history. The earlier synthetic B fixture was explicitly replaced.
JSON validation, decimal amounts and invoice snapshots remain enforced. Deleting a client with invoice history is
rejected; deleting an unused client clears its reference from drafts. Issued
invoices have no generic edit/delete operation.

For a newly provisioned development identity, the account ID equals the permanent
`DEV_ACCOUNT_ID` UUID. Future verified provider identities continue to map by
issuer/subject to a distinct stable account UUID; they do not automatically become
these development accounts. Linking development data to real identities belongs
to the later authentication phase.

## Access and atomicity

All application tables have RLS enabled. `PUBLIC`, `anon` and `authenticated` have
no application table privileges or execution grants on the two application RPCs.
Only the server service role receives the required table and function grants.
Other public-schema objects and schema-wide default privileges are untouched.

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
to runtime reads; SQL remains migration-only. Repeated record reads within one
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
not persisted in localStorage, sessionStorage, a service worker or a CDN. All
business API responses use `Cache-Control: private, no-store`.

Other clients' edits can remain in a browser's memory cache for up to 60 seconds;
reload clears that browser cache. The server cache checks the revision on every
request. There is no live-update subscription or offline replica.

The [Casdoor guide](AUTHENTICATION.md) documents login, CSRF and revocable sessions.
Cache timings from a hosted test run
are saved in `output/cache-timings.json`; they are observations, not a load-test SLA.
