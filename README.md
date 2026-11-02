# Invoice Management System

API-first implementation following the [Notion project](https://app.notion.com/p/3e0e619fcaef81ce90aed191bafb9283) and [selected stack](https://app.notion.com/p/403e619fcaef8130a7a3fcfaaf7ed5cd).

- `backend/`: Python 3.13 + FastAPI; PostgreSQL persistence, Supabase JWT verification, and the documented v1 billing workflows through invoice/PDF generation.
- `frontend/`: React + Vite + TypeScript starter. No product UI workflow is implemented.

See [backend setup, API walkthrough, and behavioral tests](backend/README.md). The live contract is `/openapi.json`; `/docs` provides interactive requests. A generated copy is in [backend/openapi.json](backend/openapi.json).

## Start development

Prerequisites for the API: Python 3.13, [uv](https://docs.astral.sh/uv/getting-started/installation/), PostgreSQL 16+, and configured Supabase Auth. Node.js 24 LTS/npm are only needed for the optional frontend starter.

```powershell
cd backend
uv sync --locked
# Configure .env using .env.example, with an empty development database initially.
uv run --env-file .env python -m app.migrate
uv run uvicorn app.main:app --reload --env-file .env --host 127.0.0.1 --port 8000
```

Liveness is available at http://127.0.0.1:8000/api/health without configuration. Business operations require database/auth configuration; see the backend guide. Liveness does not certify those dependencies. The complete API contract is at `/openapi.json`, with interactive requests at `/docs`.

To run the optional frontend starter, in another terminal:

```powershell
cd frontend
npm ci
npm run dev
```

The Vite development proxy forwards `/api` to FastAPI. For separate hosting, set `VITE_API_BASE_URL` to the API origin at build time and backend `ALLOWED_ORIGINS` to the exact frontend origin. No hosting has been provisioned.

## Checks

```powershell
cd backend
uv run ruff check .
uv run ruff format --check .
uv run --env-file .env.test pytest -q --tb=short
```

Configure the local test database as described in the backend guide. Tests fail explicitly when it is missing. They do not silently switch to an in-memory database or skip persistence checks.

```powershell
cd frontend
npm run lint
npm run build
```

Commit `backend/uv.lock` and `frontend/package-lock.json` when changing dependencies. Database credentials and secret keys belong only on the server.
