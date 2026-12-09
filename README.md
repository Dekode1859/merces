# merces

Invoice management for independent professionals. Intended GitHub repository name: `merces`, with private visibility.

Implementation follows the [Notion project](https://app.notion.com/p/3e0e619fcaef81ce90aed191bafb9283) and [selected stack](https://app.notion.com/p/403e619fcaef8130a7a3fcfaaf7ed5cd).

- `backend/`: FastAPI invoice service, signed authentication, account-scoped storage, finalization and PDF generation.
- `frontend/`: React/Vite workspace with Home, Clients, Invoices, draft editing, payment tracking and profiles/settings.

## Run the local workspace

With Docker Engine 28+ and Docker Compose, run from the repository root:

```sh
docker compose up --build -d
```

Open [the Docker dashboard](http://127.0.0.1:8080). The image serves the UI and API on one localhost port. There is no sign-in or `.env` setup. Set `MERCES_PORT` in your shell beforehand if port 8080 is in use. The Compose `data` volume holds the SQLite workspace separately from the source checkout. `docker compose down` stops the app and keeps the workspace. The `--volumes` option deletes it.

### Run from source

Requires Python 3.13, uv and Node.js/npm. Install dependencies with `uv sync --locked` in `backend/` and `npm ci` in `frontend/`. Then run from `backend/`:

```sh
uv run --locked python -m workflows.frontend --local
```

Open [the local dashboard](http://127.0.0.1:5173). The local workspace runs on loopback and needs no `.env`, credentials, or sign-in. It stores data in `.local/merces.sqlite3` at the repository root and reopens the same workspace after a restart. Set `LOCAL_DATABASE_PATH` to an absolute `.sqlite` or `.sqlite3` path for a separate workspace, or use `--port` to select another localhost port. Stop the launcher before copying the SQLite database for a backup.

## Environment configuration

[backend/.env.example](backend/.env.example) is the single template for backend,
frontend, migrations, and tests. Copy it to ignored `backend/.env` and follow its
configuration notes. It starts with development/OIDC/Supabase inputs; fill the
required values and enable only the sections for your intended setup. Existing populated
local env files are unchanged; do not overwrite one without preserving its values.

The backend does not load `.env` automatically. Use `uv run --env-file .env`
from `backend/`; the workspace launcher passes those values to Vite. For a
standalone frontend command, run `uv run --env-file ../backend/.env --no-project
npm run dev` from `frontend/` (or replace `dev` with `build` or `test:e2e`).
A production build requires production settings with no nonempty `DEV_*` values.
Existing frontend dotenv files can still supply Vite values; migrate their values
to the shared file when switching. Authentication, storage, and callback defaults are derived from the supplied configuration.

## Start local development

Requires Python 3.13, uv and Node.js/npm. No PostgreSQL server or hosted auth provider is needed.

Install dependencies with `uv sync --locked` in `backend/` and `npm ci` in `frontend/`. Configure the ignored `backend/.env` from [the example](backend/.env.example), explicitly setting:

- `APP_MODE=development`, `AUTH_MODE=development`, `DATABASE_BACKEND=sqlite`
- `DEV_DATABASE_PATH`: absolute SQLite file path, quoted if it contains spaces
- `DEV_ACCOUNT_ID`: a UUID
- `DEV_AUTH_SIGNING_KEY`: a random secret of at least 32 bytes

Leave `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, and `DATABASE_URL` empty/commented for SQLite. From `backend/`:

```powershell
uv run --env-file .env python -m workflows.frontend
```

Open http://127.0.0.1:5173. Development login/sign-up and OTP permit blank inputs. The local authentication service supplies renewable signed tokens; every protected API operation still verifies authentication and filters by the resolved account. Data stays in the configured SQLite file across restarts. Missing mode/configuration prevents startup. See [frontend setup and verification](frontend/README.md).

## Supabase REST database integration

The database integration uses Supabase's REST Data API without a Supabase SDK.
Application tables and sessions use `SUPABASE_SCHEMA` (default `merces`);
only the backend holds the secret key. Cloud and self-hosted instances use the
same schema initialization and REST storage code.
See [setup, schema, access model and verification](backend/SUPABASE.md).
All amounts are INR; domestic GST and unregistered/no-tax invoices are supported.
Account-scoped caches and pooled REST connections speed up repeated navigation.
The [Casdoor/OIDC guide](backend/AUTHENTICATION.md) covers implemented login,
revocable sessions and permanent internal account ownership.

Configure `backend/.env` with Supabase credentials and the optional development identity entries (including both development account UUIDs), then from `backend/`:

```powershell
uv run --env-file .env python -m app.migrate
uv run --env-file .env python -m workflows.supabase
uv run --env-file .env python -m workflows.frontend --account primary --port 5173
```

In another terminal, start the second permanent development account:

```powershell
uv run --env-file .env python -m workflows.frontend --account secondary --port 5174
```

The migration command needs SQL access; skip it when initialization was already
completed through Studio. Runtime REST operations do not need `DATABASE_URL`.

The two browser workspaces use different signed development identities and the
same hosted database. Real login uses the separately configured OIDC provider. Production
configuration uses `APP_MODE=production` and refuses all `DEV_*` settings. No
hosting is provisioned by these commands.

## Checks

Local API workflow, without external services:

```powershell
cd backend
uv run pytest -q tests/test_development.py
uv run python -m workflows.run --storage local-sqlite
uv run ruff check .
uv run ruff format --check .
```

The PostgreSQL integration suite is opt-in: configure `TEST_DATABASE_URL` in `.env` as described in the backend guide, then run `uv run --env-file .env pytest -q --tb=short`. Without it, SQL-dependent tests report explicit skips; they never silently select SQLite. These skips do not verify PostgreSQL behavior.

For browser tests, launch a dedicated local test workspace, then from `frontend/`:

```powershell
npm run test:e2e
npm run lint
$env:APP_MODE='production'
npm run build
```

Browser tests change their workspace's profiles and invoices. Use a separate development test path/account. Commit dependency lockfiles; keep credentials, signing keys and local database files out of Git.
