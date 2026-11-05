# merces web workspace

For the hosted Supabase database and two independent development account sessions,
see [Supabase setup and verification](../backend/SUPABASE.md). The launcher supports
`--account primary --port 5173` and `--account secondary --port 5174`; database
credentials stay on the backend.

The frontend uses the same V1 endpoints and invoice service in both environments. Runtime mode chooses the authentication and storage adapters. It never chooses an account from request input.

## UI components

The workspace uses Mantine, configured by `src/theme.ts` and the provider in
`src/main.tsx`. Reuse Mantine controls and their semantic variants; keep page
layout in `src/index.css`. `src/ui.tsx` owns the app's field validation and dialog
composition. Select menus use Mantine throughout, with searchable state/city inputs. The
client picker uses Mantine Combobox for server search and keyboard navigation.
The client dialog uses `@mantine/form`; invoice autosave retains its existing
state model. Official Mantine agent skills are checked into `.agents/skills/`
at the repository root and are local to this project.

## Local development

Install frontend dependencies with `npm ci`. Create `backend/.env` from `backend/.env.example`. Select SQLite and development authentication explicitly:

```dotenv
APP_MODE=development
AUTH_MODE=development
DATABASE_BACKEND=sqlite
DEV_DATABASE_PATH="Q:/Projects/Invoice gen/.local/workspace.sqlite3"
DEV_ACCOUNT_ID=<a UUID>
DEV_AUTH_SIGNING_KEY=<a random secret of at least 32 bytes>
```

Leave `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, and `DATABASE_URL` empty/commented for SQLite. Use an absolute path and quote paths containing spaces. The configuration and `.local/` storage are ignored by Git. This workspace already has its own ignored configuration; credentials are not committed. No PostgreSQL server, external auth account, or migration is needed for this mode.

From `backend/`:

```powershell
uv run --env-file .env python -m workflows.frontend
```

Open http://127.0.0.1:5173. The launcher starts the API and Vite on loopback. Stop it with Ctrl+C. Data stays in the explicitly configured SQLite file across API/website restarts. To start a separate empty workspace, stop the launcher and explicitly configure a different SQLite file path. Nothing is created when mode/configuration is missing.

## Authentication and ownership

Login/sign-up and OTP can advance with blank inputs only with fake development
authentication. `AUTH_MODE=oidc` uses hosted Casdoor login and backend sessions.
See [OIDC setup](../backend/AUTHENTICATION.md).

Vite authenticates to the local identity issuer with a server-only service credential. The issuer signs short-lived user JWTs for the configured development subject. Vite obtains a fresh session before expiry and attaches its bearer token to every API request, including image and PDF requests. The browser receives neither the service credential nor a stored signing key. Explicitly supplied bearer tokens are preserved and verified rather than overwritten. The development gateway rejects cross-origin requests before adding its credentials.

The API's existing authentication dependency verifies signature, issuer, audience, role, expiry and subject before resolving the account. Services and storage receive that verified account identity; reads/writes filter by it. Missing, expired, forged and wrong-purpose tokens are rejected. Other valid identities cannot read or mutate another account's clients, profiles, drafts, invoices, payment state or assets.

SQLite transactions preserve revision checks, numbering, idempotency, immutable invoice history, and atomic finalization. Calculations, validation, invoice finalization, copying and PDF rendering use the shared application code. SQLite is a local development adapter, not a claim of PostgreSQL operational equivalence.

## Cloudflare Pages

Use root directory `frontend`, build command `npm run build:pages`, and output
`dist`. Node is pinned in `.node-version`. Set build variable `APP_MODE=staging`
or `production`; both produce optimized builds with real OIDC authentication.
The same `APP_MODE` variable is available to the Pages Function at runtime.
The browser calls `/api` on its own origin; the Function selects its upstream:

| APP_MODE | Frontend custom domain | API upstream |
| --- | --- | --- |
| staging | `https://staging-merces.dekode.live` | `https://staging-merces-api.dekode.live` |
| production | `https://merces.dekode.live` | `https://merces-api.dekode.live` |

This mapping is in `functions/api/[[path]].js`. `API_ORIGIN` is no longer read;
remove it from Pages settings. Unknown/missing APP_MODE fails closed. Configure
the frontend custom domains separately in Cloudflare Pages and set each API's
FRONTEND_URL to the matching frontend origin for OIDC/CSRF.
Leave `VITE_API_BASE_URL` unset. Pages Functions proxy only `/api` requests;
static frontend assets remain on the CDN. Cookies, CSRF Origin headers and OIDC
redirects pass through the proxy, and API responses are never cached.

Use separate staging/production Pages projects with stable custom HTTPS domains.
Match each API's `FRONTEND_URL` and Casdoor callback to its Pages domain, ending
callbacks in `/api/auth/callback`. Random PR preview origins are not registered
login environments. Keep backend secrets out of Pages. Configure the Pages
runtime compatibility date to `2026-11-03` and fail closed for Functions.

GitHub PR checks build both modes and compile the Pages Function, plus validate
the API Docker image. They do not deploy or require hosted credentials. Require
these checks in repository branch protection before enabling automatic staging
deployment; production deployment remains manual.

## Verification

Start the local launcher with a **separate test database path and test identity**, then run in `frontend/`:

```powershell
npx playwright install chromium
npm run test:e2e
npm run lint
$env:APP_MODE='production'
npm run build
```

Browser tests create/update profiles and invoices. Never point them at personal or production data. `MERCES_WEB_URL` changes the test URL; `PLAYWRIGHT_CHROMIUM_EXECUTABLE` selects an existing Chromium executable.

The tests cover guest navigation, blank forms, profile/client management, invoice save/resume/finalization, PDF download, payment state, copy/delete, GST, overrides, conflicting saves, interrupted connectivity, idempotent recovery, branding, settings, account-safe token forwarding and renewal. The token-client tests use a controlled clock; business workflows use the actual API and SQLite adapter. Mobile sharing/printing still requires physical-device verification.

From `backend/`, the original dataset can exercise every documented operation with local storage and signed tokens:

```powershell
uv run python -m workflows.run --storage local-sqlite
```

PostgreSQL regression tests remain separate and use `.env`. `npm run contracts` regenerates frontend types from the checked-in backend OpenAPI export.
