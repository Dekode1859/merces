# Invoice Management System

Minimal development scaffold following the [selected Notion tech stack](https://app.notion.com/p/403e619fcaef8130a7a3fcfaaf7ed5cd).

- `backend/`: Python 3.13 + FastAPI, with a liveness endpoint and OpenAPI docs.
- `frontend/`: React + Vite + TypeScript, built as static assets.
- Supabase Auth and hosted PostgreSQL are selected for future integration.

## Run locally

Prerequisites: Python 3.13, [uv](https://docs.astral.sh/uv/getting-started/installation/), and Node.js 24 LTS with npm.

In one terminal, from the repository root:

```powershell
cd backend
uv sync --locked
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

In a second terminal, from the repository root:

```powershell
cd frontend
npm ci
npm run dev
```

Open the URL printed by Vite (normally http://localhost:5173) and click **Check API connection**. API documentation is at http://127.0.0.1:8000/docs, and liveness is at http://127.0.0.1:8000/api/health. Liveness does not indicate that database/auth services are configured.

No environment file or Supabase credentials are required for this starter. The frontend's development proxy forwards `/api` to FastAPI. Copy the relevant `.env.example` to `.env` when configuration is needed. To load a backend `.env`, add `--env-file .env` to the uvicorn command.

## Checks

```powershell
cd backend
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

```powershell
cd frontend
npm run lint
npm run build
```

Commit both `backend/uv.lock` and `frontend/package-lock.json` when changing dependencies.

## Implementation boundaries

The web client calls our FastAPI API for application data. Future Supabase Auth SDK usage belongs in one frontend auth integration. FastAPI will verify provider identity, map it to internal account IDs, and own authorization and invoice rules. Add narrow auth and repository adapters when those integrations are implemented; do not put provider types in domain services or call Supabase table endpoints from invoice components.

Database library/ORM, PDF renderer, API hosting, and CDN vendor remain undecided in Notion. This scaffold does not create Supabase resources, tables, login flows, invoice features, migrations, or deployment infrastructure. Future database connections belong only in the backend. Use only Supabase publishable keys in frontend configuration; database credentials and secret keys belong only on the server.

For a separately hosted static frontend, set `VITE_API_BASE_URL` to the API origin at build time and set backend `ALLOWED_ORIGINS` to the exact frontend origin. The initial CORS configuration permits only GET requests; extend it alongside authenticated application endpoints. `npm run build` writes `frontend/dist/`. No hosting has been provisioned.
