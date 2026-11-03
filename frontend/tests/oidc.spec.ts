import { test, expect, type Page } from "@playwright/test";

// Run against `python -m workflows.oidc_browser`, never a hosted provider.
test.skip(!process.env.MERCES_OIDC_TEST, "Requires the isolated loopback OIDC server");

async function login(page: Page, user: "alice" | "bob") {
  await page.goto("/#/login");
  await page.getByRole("button", { name: "Continue to sign in", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Test identity provider" })).toBeVisible();
  await page.getByLabel("Test user").selectOption(user);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { name: /^Hello/ })).toBeVisible();
}

test("OIDC redirects, durable session, scoped data, CSRF and logout across tabs", async ({ page, context }) => {
  await login(page, "alice");
  const session = await (await page.request.get("/api/auth/session")).json();
  expect(session.authenticated).toBe(true);
  const cookie = (await context.cookies()).find((c) => c.name === "merces-session")!;
  expect(cookie.httpOnly).toBe(true);
  expect(cookie.sameSite).toBe("Lax");
  const me = await (await page.request.get("/api/v1/me")).json();
  expect(me.email).toBe("alice@example.com");
  expect((await page.request.post("/api/v1/clients", { data: { display_name: "Forbidden" } })).status()).toBe(403);
  const title = `Alice browser ${Date.now()}`;
  await page.getByRole("link", { name: "Clients", exact: true }).click();
  await page.getByRole("button", { name: "+ New client", exact: true }).click();
  const form = page.getByRole("dialog");
  await form.getByLabel("Display name").fill(title);
  await form.getByRole("button", { name: "Save client", exact: true }).click();
  await expect(form).not.toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: title, exact: true })).toBeVisible();
  const alice = await (await page.request.get("/api/v1/clients")).json();
  const client = alice.items.find((c: { display_name: string }) => c.display_name === title);
  expect(client).toBeTruthy();
  const other = await context.newPage();
  await other.goto("/#/clients");
  await expect(other.getByRole("button", { name: title, exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Log out", exact: true }).click();
  await expect(page).toHaveURL(/\/#\/$/);
  await expect(page.getByRole("button", { name: "Log out", exact: true })).not.toBeVisible();
  await expect(other.getByRole("button", { name: title, exact: true })).not.toBeVisible();
  expect((await page.request.get("/api/v1/me")).status()).toBe(401);
  await login(page, "bob");
  const bob = await (await page.request.get("/api/v1/me")).json();
  expect(bob.id).not.toBe(me.id);
  await page.getByRole("link", { name: "Clients", exact: true }).click();
  await expect(page.getByRole("button", { name: title, exact: true })).not.toBeVisible();
  expect((await page.request.get(`/api/v1/clients/${client.id}`)).status()).toBe(404);
  await page.getByRole("button", { name: "Log out", exact: true }).click();
  await expect(page).toHaveURL(/\/#\/$/);
  await login(page, "alice");
  expect((await (await page.request.get("/api/v1/me")).json()).id).toBe(me.id);
  await page.getByRole("link", { name: "Clients", exact: true }).click();
  await expect(page.getByRole("button", { name: title, exact: true })).toBeVisible();
  expect(await page.evaluate(() => Object.keys(localStorage))).toEqual([]);
  await page.screenshot({ path: "../output/oidc-alice-workspace.png", fullPage: true });
});
