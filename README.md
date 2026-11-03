# merces

Invoice management for independent professionals. Intended GitHub repository name: `merces`, with private visibility.

Implementation follows the [Notion project](https://app.notion.com/p/3e0e619fcaef81ce90aed191bafb9283) and [selected stack](https://app.notion.com/p/403e619fcaef8130a7a3fcfaaf7ed5cd).

- `backend/`: FastAPI invoice service, signed authentication, account-scoped storage, finalization and PDF generation.
- `frontend/`: React/Vite workspace with Home, Clients, Invoices, draft editing, payment tracking and profiles/settings.

## Start local development

Requires Python 3.13, uv and Node.js/npm. No PostgreSQL server or hosted auth provider is needed.

Install dependencies with `uv sync --locked` in `backend/` and `npm ci` in `frontend/`. Configure the ignored `backend/.env.development.local` from [the example](backend/.env.development.example), explicitly setting:

- `APP_MODE=development`
- `DEV_DATABASE_PATH`: absolute SQLite file path, quoted if it contains spaces
- `DEV_ACCOUNT_ID`: a UUID
- `DEV_AUTH_SIGNING_KEY`: a random secret of at least 32 bytes

This workspace has a local configuration already. From `backend/`:

```powershell
uv run --env-file .env.development.local python -m workflows.frontend
```

Open http://127.0.0.1:5173. Development login/sign-up and OTP permit blank inputs. The local authentication service supplies renewable signed tokens; every protected API operation still verifies authentication and filters by the resolved account. Data stays in the configured SQLite file across restarts. Missing mode/configuration prevents startup. See [frontend setup and verification](frontend/README.md).

## Production / provider integration

Set `APP_MODE=production`, `DATABASE_URL` and `SUPABASE_URL` using `backend/.env.example`. Production selects PostgreSQL and the external identity verifier, rejects `DEV_*` settings, and never creates a local account/database. Apply migrations before starting the API:

```powershell
cd backend
uv run --env-file .env python -m app.migrate
uv run uvicorn app.main:app --env-file .env --host 127.0.0.1 --port 8000
```

See [backend setup and contract](backend/README.md). The live contract is `/openapi.json`, interactive requests are at `/docs`, and the generated contract is `backend/openapi.json`. `/api/health` reports process liveness on a configured application, not dependency readiness.

The hosted frontend authentication/session integration remains separate work. Production frontend builds require `APP_MODE=production`; development form bypass and the local token resolver are excluded. `VITE_API_BASE_URL` selects the hosted API origin; backend `ALLOWED_ORIGINS` must match the frontend origin. No hosting has been provisioned.

## Checks

Local API workflow, without external services:

```powershell
cd backend
uv run pytest -q tests/test_development.py
uv run python -m workflows.run --storage local-sqlite
uv run ruff check .
uv run ruff format --check .
```

The PostgreSQL integration suite is independent: configure `.env.test` as described in the backend guide, then run `uv run --env-file .env.test pytest -q --tb=short`. Missing PostgreSQL configuration fails explicitly; those tests never silently select SQLite.

For browser tests, launch a dedicated local test workspace, then from `frontend/`:

```powershell
npm run test:e2e
npm run lint
$env:APP_MODE='production'
npm run build
```

Browser tests change their workspace's profiles and invoices. Use a separate development test path/account. Commit dependency lockfiles; keep credentials, signing keys and local database files out of Git.
