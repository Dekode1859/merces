import assert from "node:assert/strict";
import { test } from "node:test";
import { onRequest } from "../functions/api/[[path]].js";

for (const [mode, frontend, api] of [
  ["staging", "staging-merces.dekode.live", "staging-merces-api.dekode.live"],
  ["production", "merces.dekode.live", "merces-api.dekode.live"],
]) {
  test(`${mode} forwards requests only to its API host`, async (t) => {
    t.mock.method(globalThis, "fetch", async (request) => {
      assert.equal(request.url, `https://${api}/api/v1/me?check=1`);
      return Response.json({ authenticated: false }, { status: 401 });
    });
    const response = await onRequest({
      request: new Request(`https://${frontend}/api/v1/me?check=1`),
      // A stale dashboard API_ORIGIN cannot override the environment mapping.
      env: { APP_MODE: mode, API_ORIGIN: "https://wrong-environment.example.com" },
    });
    assert.equal(response.status, 401);
  });
}

for (const mode of [undefined, "development", "invalid", "toString"]) {
  test(`proxy refuses invalid mode: ${mode}`, async () => {
    const response = await onRequest({
      request: new Request("https://staging-merces.dekode.live/api/health"),
      env: { APP_MODE: mode },
    });
    assert.equal(response.status, 503);
    assert.equal(response.headers.get("cache-control"), "no-store");
  });
}

test("proxy preserves OIDC redirects, both cookies, request body and CSRF origin", async (t) => {
  t.mock.method(globalThis, "fetch", async (request, init) => {
    assert.equal(request.url, "https://staging-merces-api.dekode.live/api/auth/callback?code=one-use-code");
    assert.equal(init.redirect, "manual");
    assert.equal(init.cache, "no-store");
    assert.equal(init.headers.get("host"), null);
    assert.equal(init.headers.get("origin"), "https://staging-merces.dekode.live");
    assert.equal(init.headers.get("cookie"), "__Host-merces-login=browser");
    assert.equal(init.headers.get("x-csrf-token"), "csrf");
    assert.equal(await request.text(), "payload");
    const headers = new Headers({ Location: "https://staging-merces.dekode.live/#/home" });
    headers.append("Set-Cookie", "__Host-merces-session=session; Secure; HttpOnly; Path=/");
    headers.append("Set-Cookie", "__Host-merces-login=; Max-Age=0; Secure; Path=/");
    return new Response(null, { status: 303, headers });
  });
  const response = await onRequest({
    request: new Request("https://staging-merces.dekode.live/api/auth/callback?code=one-use-code", {
      method: "POST", body: "payload",
      headers: { Host: "staging.example.com", Origin: "https://staging-merces.dekode.live", Cookie: "__Host-merces-login=browser", "X-CSRF-Token": "csrf" },
    }),
    env: { APP_MODE: "staging" },
  });
  assert.equal(response.status, 303);
  assert.equal(response.headers.get("location"), "https://staging-merces.dekode.live/#/home");
  assert.equal(response.headers.getSetCookie().length, 2);
  assert.equal(response.headers.get("cache-control"), "no-store");
});

test("proxy refuses an API origin that would loop back into Pages", async () => {
  const response = await onRequest({
    request: new Request("https://staging-merces-api.dekode.live/api/health"),
    env: { APP_MODE: "staging" },
  });
  assert.equal(response.status, 503);
});

test("proxy streams PDF bytes and preserves API errors", async (t) => {
  t.mock.method(globalThis, "fetch", async () => new Response(new Uint8Array([37, 80, 68, 70]), {
    headers: { "Content-Type": "application/pdf", "Content-Disposition": "attachment; filename=invoice.pdf" },
  }));
  const response = await onRequest({ request: new Request("https://staging-merces.dekode.live/api/v1/invoices/id/pdf"), env: { APP_MODE: "staging" } });
  assert.equal(response.headers.get("content-type"), "application/pdf");
  assert.match(response.headers.get("content-disposition"), /invoice.pdf/);
  assert.equal(await response.text(), "%PDF");
  t.mock.method(globalThis, "fetch", async () => Response.json({ code: "UNAUTHENTICATED" }, { status: 401 }));
  const denied = await onRequest({ request: new Request("https://staging-merces.dekode.live/api/v1/me"), env: { APP_MODE: "staging" } });
  assert.equal(denied.status, 401);
  assert.deepEqual(await denied.json(), { code: "UNAUTHENTICATED" });
});

test("unreachable API returns an uncached failure", async (t) => {
  t.mock.method(globalThis, "fetch", async () => { throw new Error("private upstream details"); });
  t.mock.method(console, "error", () => {});
  const response = await onRequest({ request: new Request("https://staging-merces.dekode.live/api/health"), env: { APP_MODE: "staging" } });
  assert.equal(response.status, 502);
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.equal((await response.json()).code, "API_UNAVAILABLE");
});
