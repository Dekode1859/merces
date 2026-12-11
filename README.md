# Merces

Merces is a source-available, self-hosted invoicing workspace for independent professionals in India. Manage clients and billing profiles, draft and issue INR invoices, download branded PDFs, and track payments. Merces supports domestic GST and invoices without GST.

| Mode | Intended use | Storage and access |
| --- | --- | --- |
| Local | One person using Merces on their own machine | SQLite and direct dashboard access without sign-in |
| Production | Multiple accounts on infrastructure you operate | PostgreSQL or Supabase with sign-in through an OpenID Connect provider |

## Run locally

### Windows desktop preview

Run the Windows x64 setup EXE and launch Merces from the Start menu. Setup keeps invoices, clients, and settings in the existing workspace or uses %LOCALAPPDATA%\Merces\Data for a new one. To use a different location, select **Choose a different folder for invoice data**. Browse to a parent folder and Setup creates a Merces Data folder inside it. Uninstalling Merces preserves the workspace.

Setup installs Microsoft's WebView2 Runtime if it is missing, which requires an internet connection.

Merces 0.1.3 asks you to set up your billing profile when you open the app without one. Choose **Set up later** to open the dashboard and come back to it from **Profile**.

To upgrade, close Merces and run the Windows x64 installer from [GitHub Releases](https://github.com/Dekode1859/merces/releases). Keep your existing installation and data folders. The Windows preview installer is unsigned and updates are installed manually.

To build the installer, install x64 Python 3.13, uv, the Node.js version in [the frontend version file](frontend/.node-version), and Inno Setup 6. From PowerShell at the repository root, run

~~~powershell
.\packaging\windows\build.ps1 -Version 0.1.3
~~~

Pass -Iscc to supply a custom path to ISCC.exe. The setup EXE is written to output/windows/. Each build includes [the preview agreement](packaging/windows/AGREEMENT.txt) and [the repository license](LICENSE) as they appear at build time.

### Docker

Install Docker with Compose. Use Docker Engine 28 or newer for the [localhost port binding](https://docs.docker.com/engine/network/port-publishing/). From the repository root, run

```sh
docker compose up --build -d
```

Open [http://127.0.0.1:8080](http://127.0.0.1:8080). Merces opens the dashboard directly. Set up your billing profile, create a client, and start an invoice from the dashboard or the client's record.

The container serves the UI and API on one port. Local mode requires no `.env` file, external database, or identity provider. Keep it bound to localhost. Set `MERCES_PORT` before starting Compose if port 8080 is occupied.

Docker stores SQLite data in the Compose `data` volume. `docker compose down` keeps the volume. `docker compose down --volumes` deletes it and its contents. Run `docker compose logs -f merces` to inspect startup or request errors.

### Run from source

Install Python 3.13, uv, and the Node.js version in [`.node-version`](frontend/.node-version). From the repository root, run

```sh
cd frontend
npm ci
cd ../backend
uv sync --locked
uv run --locked python -m workflows.frontend --local
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173). The launcher starts FastAPI and Vite on loopback. Data goes to `.local/merces.sqlite3` at the repository root, separate from the Docker volume. Use `--port` to change the browser port and set `LOCAL_DATABASE_PATH` to an absolute `.sqlite` or `.sqlite3` path to select another database. Stop the launcher before copying the SQLite file for a backup.

## Deploy in production

Production serves a built React frontend and a separate FastAPI process. Serve the frontend over HTTPS and forward `/api` to FastAPI on the same public origin. Keep `VITE_API_BASE_URL` unset for this setup. The bundled Cloudflare Pages function selects `STAGING_API_ORIGIN` or `PRODUCTION_API_ORIGIN` from its runtime bindings according to `APP_MODE`. Each upstream must be a separate HTTPS origin. [Pages setup](frontend/README.md#cloudflare-pages)

1. **Configure OpenID Connect.** Create a confidential client in your provider. Set `FRONTEND_URL` to your public HTTPS origin and register that origin followed by `/api/auth/callback` as the callback URL. Registration and password recovery are configured in the identity provider. [OIDC setup and session behavior](backend/AUTHENTICATION.md)
2. **Configure storage.** For Supabase, use `DATABASE_BACKEND=supabase-rest`, set `SUPABASE_URL` to the project HTTPS origin, and provide `SUPABASE_SECRET_KEY` to the backend. Expose the application schema to the Supabase Data API. The default schema is `merces` and can be selected with `SUPABASE_SCHEMA`. Direct PostgreSQL is also available with `DATABASE_BACKEND=postgresql` and a runtime `DATABASE_URL`. [Supabase and schema setup](backend/SUPABASE.md)
3. **Provision the database.** Build the API image and apply the checked-in schema before accepting traffic. The migration command needs `DATABASE_URL` with SQL access. In the Supabase REST setup the running API uses the Data API instead of that SQL connection.

   ```sh
   docker build -f backend/Dockerfile -t merces-api .
   docker run --rm --env-file .env.production.local merces-api python -m app.migrate
   ```

4. **Build and start the deployment.** Build `frontend/` with `APP_MODE=production` using `npm ci` and `npm run build`. Publish `frontend/dist/`. Run the API image on port 8000 within your deployment network. Set `APP_MODE=production`, `AUTH_MODE=oidc`, `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `FRONTEND_URL`, and your selected storage settings on the API. Supply secrets at runtime. Production rejects nonempty `DEV_*` settings.
5. **Check the deployed path.** `/api/health` checks process liveness. Sign in through your configured provider, open the workspace, and issue and export a test invoice to check the full path. Use a separate identity client and database for staging. [API deployment details](backend/README.md#deployment)

Use [the environment template](backend/.env.example) as a variable reference and replace the example values with your own. The example `.env.production.local` path is ignored by Git.

## Project structure

| Path | Responsibility |
| --- | --- |
| [`frontend/src/`](frontend/src/) | React and Mantine workspace, draft editor, API client, and browser cache |
| [`backend/app/main.py`](backend/app/main.py) | FastAPI application, mode-specific wiring, and HTTP middleware |
| [`backend/app/invoices/`](backend/app/invoices/) | Draft and issuance rules, calculations, reporting, and PDF rendering |
| [`backend/app/workspace/`](backend/app/workspace/) and [`backend/app/profiles/`](backend/app/profiles/) | Account settings, client records, and billing profiles |
| [`record_transaction.py`](backend/app/record_transaction.py), [`SQLite`](backend/app/development/storage.py), and [`Supabase REST`](backend/app/supabase_rest.py) | Shared record operations and their storage implementations |
| [`backend/app/oidc.py`](backend/app/oidc.py) and [`session_store.py`](backend/app/session_store.py) | OIDC code exchange, session cookies, CSRF checks, and session storage |
| [`backend/supabase/migrations/`](backend/supabase/migrations/) | PostgreSQL schema, constraints, permissions, and database functions |
| [`backend/tests/`](backend/tests/), [`backend/workflows/`](backend/workflows/), and [`frontend/tests/`](frontend/tests/) | API, integration, and Playwright browser tests |
| [`Dockerfile`](Dockerfile), [`compose.yaml`](compose.yaml), and [`backend/Dockerfile`](backend/Dockerfile) | Local workspace packaging and the independent production API image |

### Account ownership and invoice integrity

Both modes use the same `/api/v1` business routes and scope data to an internal account ID. Local mode resolves one account from the SQLite file. Production uses the OIDC Authorization Code flow with PKCE. The API maps the verified issuer and subject to an account ID and issues a revocable session cookie with `Secure`, `HttpOnly`, and `SameSite=Lax`. Production mutations check the request origin and a session CSRF token. The local Docker setup publishes only on loopback, and the local API checks the host and browser request origin.

Draft updates use revision checks so stale saves can be detected. Issuance validates the saved draft and writes the invoice snapshot, sequence number, and idempotency result in one transaction. Issued content stays fixed when a client or billing profile changes. Payment status can still change, and PDFs are generated from the issued snapshot.

`/docs` and `/openapi.json` describe the running mode. The checked-in [local contract](backend/openapi.local.json) requires no credentials. The [OIDC contract](backend/openapi.json) describes cookies, the browser login redirects, session responses, and the `Origin` and `X-CSRF-Token` headers. Regenerate both from `backend/` with `uv run --locked python -m app.export_openapi`. [API reference](backend/README.md#operations)

## Development and verification

Run backend tests and lint from `backend/` after `uv sync --locked`.

```sh
uv run --locked pytest -q
uv run --locked ruff check .
uv run --locked ruff format --check .
```

PostgreSQL and PostgREST integration checks need disposable test services. Tests that require unavailable services report skips. Use the [backend test setup](backend/README.md#tests-and-verification) for those checks and the [dataset walkthrough](backend/workflows/README.md) for the API workflow runner.

For browser checks, install Chromium with `npx playwright install chromium` from `frontend/` after `npm ci`. Use a dedicated workspace because the tests modify profiles, clients, and invoices. The following example starts an isolated Compose project. Run it from the repository root in a POSIX shell, or set the same environment variables in your shell.

```sh
MERCES_PORT=8081 docker compose -p merces-test up --build -d --wait
cd frontend
MERCES_LOCAL_TEST=1 MERCES_WEB_URL=http://127.0.0.1:8081 npm run test:local
```

For signed development identities and the loopback OIDC test provider, see the [frontend verification guide](frontend/README.md) and [OIDC verification](backend/AUTHENTICATION.md#verification).

## License and commercial use

Merces project code is available under the [PolyForm Noncommercial License 1.0.0](LICENSE). The license covers noncommercial use, modification, and sharing subject to its terms. Commercial use outside those permissions requires a separate written agreement. Contact the [maintainer](https://github.com/Dekode1859) for commercial licensing.

Third-party material retains its own license. The bundled India locations dataset comes with a [separate Open Database License notice](backend/app/data/india-locations.LICENSE).
