# Casdoor authentication

Implemented from the [Casdoor / OIDC brief](https://app.notion.com/p/40de619fcaef81778286f3699ef80a81). Supabase remains the database; the configured OIDC runtime uses no Supabase Auth session or Supabase SDK.

## Hosted setup

Copy `.env.example` to ignored `.env` and set `APP_MODE=development`, populate Supabase/OIDC credentials, and leave `DEV_*` commented. OIDC and REST storage are selected from those inputs. Set `FRONTEND_URL=http://127.0.0.1:5186`; the derived callback is `http://127.0.0.1:5186/api/auth/callback`. Register that exact callback in Casdoor.

For self-hosted REST storage, set `SUPABASE_SCHEMA=merces` and use the instance's
service-role JWT in `SUPABASE_SECRET_KEY`. Session tables and RPCs use that same
schema (`merces` by default), as do direct PostgreSQL sessions.
OIDC configuration stays independent of this database selection. See the
[self-hosted setup](SUPABASE.md#self-hosted-setup) before provisioning.

```powershell
uv run --env-file .env python -m app.migrate
uv run --env-file .env python -m workflows.frontend --port 5186
```

The issuer is `https://auth.dekode.live`; discovery must advertise that exact issuer and HTTPS endpoints. Production uses `.env.example`, `APP_MODE=production`, `AUTH_MODE=oidc`, HTTPS frontend/callback origins and no `DEV_*` settings. Proxy `/api` to FastAPI at the frontend origin. Exclude callback query parameters from reverse-proxy logs; Uvicorn redacts its own callback access logs.

The frontend build uses `APP_MODE=production`. Development with `AUTH_MODE=oidc` also uses real login. Fake login is restricted to explicit development authentication. Vite never injects development tokens in OIDC mode. Same-origin API proxying is recommended; separate origins must account for browser cookie restrictions.

## Flow and endpoints

- `GET /api/auth/login`: Authorization Code with PKCE S256, state, nonce, and a browser-bound ten-minute single-use transaction.
- `GET /api/auth/callback`: confidential server-side code exchange; trusted JWKS signature, exact issuer/audience, expiry, issued-at, nonce, authorized-party and optional access-token-hash validation. Only ID tokens obtained in this exchange establish identity. Arbitrary bearer tokens cannot authenticate business routes. Failures redirect to safe login error codes.
- `GET /api/auth/session`: authenticated flag, internal account UUID, CSRF token and expiry.
- `POST /api/auth/logout`: revoke current session and clear cookie.
- `POST /api/auth/logout-all`: revoke all Merces sessions for the current account.

The browser receives an opaque random secret in a host-only HttpOnly, Secure, SameSite=Lax, Path=/ cookie (`__Host-merces-session`). Only its SHA-256 hash is stored in `<schema>.auth_sessions`. HTTP cookies are permitted only for explicit loopback development. Sessions and login transactions persist in the database and survive API restarts. Login revokes the browser's previous session. Provider tokens and client secrets are never persisted or sent to JavaScript.

Every business request rechecks the session and active account before using cached data. Mutations, including logout, require `Origin` equal to `FRONTEND_URL` and the session's `X-CSRF-Token`. Credentialed CORS permits only that origin. Auth/business responses use `Cache-Control: private, no-store`. API queries are cached in memory and cleared on logout, identity changes, expiry or authorization rejection. BroadcastChannel clears other tabs on login/logout. Previous-session responses cannot populate a new session.

If a session expires while editing an invoice, Merces saves a temporary draft checkpoint in that tab's session storage. Signing back in as the same verified account within 30 minutes restores it and compares it to the latest saved draft. A different sign-in, explicit logout, or deliberate departure from a recovered editor clears the checkpoint. Unconfirmed finalization requests retain only the draft ID, revision and idempotency key in account-scoped session storage so the same tab can check the outcome after reloading.

Sessions expire at the earlier of the ID-token expiry and `SESSION_TTL_SECONDS` (default eight hours, maximum 24 hours). Expiry requires signing in again; refresh tokens are not stored. Logout revokes Merces sessions; Casdoor's SSO session remains under Casdoor's controls. Disabling a Merces account blocks sessions immediately. Provider-only account-status changes take effect at next login or expiry; provider backchannel logout is not implemented.

Verified email is required by default (`OIDC_REQUIRE_VERIFIED_EMAIL=true`). Registration, email verification, password recovery and identity-provider choices run on Casdoor according to its application configuration. Merces does not collect provider passwords. Login grants no paid entitlement.

## Permanent ownership

`<schema>.accounts.id` is the permanent application UUID. Verified `(identity_issuer, identity_subject)` maps the opaque external identity to that UUID. Email and display name are separate metadata and never ownership keys. Business tables and sessions reference `account_id`; composite foreign keys reject cross-account parent links. Pre-login transactions and the migration ledger are system metadata without user ownership.

At sign-in, `name` (or `preferred_username`) from the verified ID token initializes
an empty account display name. When those claims are absent, the configured
UserInfo endpoint may supply them after its subject matches the ID token.
Existing names, including edits made in Profile, are preserved. Existing blank
accounts pick up the provider name on their next sign-in; no schema change is
needed. The workspace uses `/api/v1/me` for the greeting and account identity.

Synthetic development identities remain separate from real Casdoor users. Matching emails never silently merge identities or transfer fixtures. A deliberate transfer requires an explicit administrative decision.

## Verification

`tests/test_oidc.py` uses real loopback HTTP discovery, RSA/JWKS, code exchange and PKCE. It checks replay/browser binding, invalid claims, key rotation, durable session restoration, CSRF, expiry/revocation and two-account isolation. Its PostgREST test runs actual session RPCs against disposable PostgreSQL. These tests use a test provider, not hosted Casdoor credentials.

Start `uv run python -m workflows.oidc_browser`, then from `frontend/`:

```powershell
$env:MERCES_WEB_URL='http://127.0.0.1:5187'
$env:MERCES_OIDC_TEST='1'
npx playwright test tests/oidc.spec.ts
```

This isolated browser test verifies full redirects, cookie restoration, client creation, reload persistence, CSRF rejection, logout across tabs and Alice/Bob isolation. Hosted Casdoor login, signup and recovery require separate checks with real provider accounts.

On 2026-11-03, the user completed hosted Casdoor signup/email verification and,
after the signing-key HTTP request fix, confirmed a successful workspace login.
The hosted database contained the resulting Casdoor account and active session.
Hosted session RPC checks passed for browser binding, single use, creation,
lookup and revocation; public roles had no session-table/function access.
Password recovery and a second real Casdoor account remain unverified.
