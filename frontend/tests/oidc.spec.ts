import { chooseOption } from "./select";
import { test, expect, type Page } from "@playwright/test";

// Run against `python -m workflows.oidc_browser`, never a hosted provider.
test.skip(!process.env.MERCES_OIDC_TEST, "Requires the isolated loopback OIDC server");

async function login(page: Page, user: "alice" | "bob") {
  await page.goto("/#/login");
  await signIn(page, user);
  await expect(page.getByRole("heading", { name: /^Hello/ })).toBeVisible();
}

async function signIn(page: Page, user: "alice" | "bob") {
  await page.getByRole("button", { name: "Continue to sign in", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Test identity provider" })).toBeVisible();
  await page.getByLabel("Test user").selectOption(user);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

async function recoveryDraft(page: Page) {
  const session = await (await page.request.get("/api/auth/session")).json();
  const headers = { Origin: new URL(page.url()).origin, "X-CSRF-Token": session.csrf_token };
  const billing_address = { line1: "12 Test Road", city: "Mumbai", country: "IN" };
  expect((await page.request.put("/api/v1/issuer-profile", {
    headers, data: { display_name: "Recovery Studio", billing_address },
  })).ok()).toBeTruthy();
  const created = await page.request.post("/api/v1/clients", {
    headers, data: { display_name: `Recovery client ${crypto.randomUUID()}`, billing_address },
  });
  expect(created.status()).toBe(201);
  const client = await created.json();
  const draftResponse = await page.request.post("/api/v1/drafts", {
    headers, data: { client_id: client.id, line_items: [
      { description: "Consultation", quantity_value: "1", unit_rate: "100" },
    ] },
  });
  expect(draftResponse.status()).toBe(201);
  const draft = await draftResponse.json();
  await page.goto(`/#/draft/${draft.id}`);
  await expect(page.getByLabel("Description", { exact: true })).toHaveValue("Consultation");
  return { client, draft, headers };
}

for (const mode of ["same account", "different account", "conflicting save"] as const) {
  test(`draft recovery after an expired save with ${mode}`, async ({ page, context }) => {
    await page.setViewportSize({ width: mode === "same account" ? 390 : 1440, height: 800 });
    await login(page, "alice");
    const { draft, headers } = await recoveryDraft(page);
    const endpoint = `/api/v1/drafts/${draft.id}`;
    if (mode === "conflicting save") {
      const response = await page.request.patch(endpoint, { headers, data: {
        expected_revision: draft.revision,
        line_items: [{ description: "Saved elsewhere", quantity_value: "1", unit_rate: "100" }],
      } });
      expect(response.ok()).toBeTruthy();
    }
    // Remove the real session cookie so autosave receives a genuine API 401.
    await context.clearCookies({ name: "merces-session" });
    await page.getByLabel("Description", { exact: true }).fill("Pending edit");
    await expect(page.getByText("Your session expired. Sign in to continue your invoice.")).toBeVisible();
    await signIn(page, mode === "different account" ? "bob" : "alice");
    if (mode === "different account") {
      await expect(page.getByRole("heading", { name: "Hello, Bob." })).toBeVisible();
      await expect(page.getByText("Pending edit")).toHaveCount(0);
      expect((await page.request.get(endpoint)).status()).toBe(404);
      expect(await page.evaluate(() => sessionStorage.getItem("merces-draft-recovery"))).toBeNull();
      return;
    }
    await expect(page).toHaveURL(new RegExp(`/draft/${draft.id}$`));
    await expect(page.getByLabel("Description", { exact: true })).toHaveValue("Pending edit");
    if (mode === "conflicting save") {
      const conflict = page.getByRole("dialog", { name: "This draft changed elsewhere" });
      await expect(conflict).toBeVisible();
      expect((await (await page.request.get(endpoint)).json()).line_items[0].description).toBe("Saved elsewhere");
      await conflict.getByRole("button", { name: "Keep my edits & save" }).click();
    }
    await expect(page.getByRole("status")).toHaveText("Saved");
    expect((await (await page.request.get(endpoint)).json()).line_items[0].description).toBe("Pending edit");
    expect(await page.evaluate(() => sessionStorage.getItem("merces-draft-recovery"))).toBeNull();
  });
}

test("an expired first save restores the new invoice and its selected client", async ({ page, context }) => {
  await login(page, "alice");
  const { client } = await recoveryDraft(page);
  await page.goto("/#/draft/new");
  const picker = page.getByRole("combobox", { name: "Client", exact: true });
  await picker.click();
  await page.getByRole("combobox", { name: "Search clients", exact: true }).fill(client.display_name);
  await page.getByRole("option", { name: client.display_name, exact: true }).click();
  await page.getByLabel("Description", { exact: true }).fill("New invoice work");
  await context.clearCookies({ name: "merces-session" });
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByText("Your session expired. Sign in to continue your invoice.")).toBeVisible();
  await signIn(page, "alice");
  await expect(page.getByLabel("Description", { exact: true })).toHaveValue("New invoice work");
  await expect(picker).toHaveText(client.display_name);
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page).toHaveURL(/\/draft\/[\da-f-]{36}$/);
  const draftId = new URL(page.url()).hash.split("/")[2];
  const saved = await (await page.request.get(`/api/v1/drafts/${draftId}`)).json();
  expect(saved.client_id).toBe(client.id);
  expect(saved.line_items[0].description).toBe("New invoice work");
});

for (const committed of [true, false]) {
  test(`reload recovers finalization when the first request ${committed ? "committed" : "never reached the API"}`, async ({ page }) => {
    await page.setViewportSize({ width: committed ? 390 : 1440, height: 800 });
    await login(page, "alice");
    const { client, draft } = await recoveryDraft(page);
    const expected = await (await page.request.get("/api/v1/invoices?sort=-invoice_number")).json();
    const nextNumber = 1 + Math.max(0, ...expected.items.map((invoice: { invoice_number: number }) => invoice.invoice_number));
    const finalize = `**/drafts/${draft.id}/finalize`;
    const keys: string[] = [];
    let originalInvoice: string | undefined;
    await page.route(finalize, async (route) => {
      keys.push(route.request().headers()["idempotency-key"]);
      if (committed && keys.length === 1) {
        const response = await route.fetch();
        expect(response.status()).toBe(201);
        originalInvoice = (await response.json()).invoice_id;
      }
      if (keys.length <= 2) await route.fulfill({ status: 503, json: { message: "Response lost" } });
      else await route.continue();
    });
    await page.getByRole("button", { name: "Review invoice", exact: true }).click();
    await page.getByRole("button", { name: "Finalize invoice", exact: true }).click();
    await expect(page.getByText(/Finalization status is unknown/)).toBeVisible();
    await page.reload();
    if (committed) {
      await expect(page.getByRole("heading", { name: /Invoice \d+ was issued/ })).toBeVisible();
      const mismatched = await page.request.get(
        `/api/v1/drafts/${draft.id}/finalization?expected_revision=${draft.revision + 1}`,
        { headers: { "Idempotency-Key": keys[0] } },
      );
      expect(mismatched.status()).toBe(409);
      await page.goto("/#/invoices");
      await page.getByRole("link", { name: "Check finalization", exact: true }).click();
      await expect(page.getByRole("heading", { name: /Invoice \d+ was issued/ })).toBeVisible();
    } else {
      await expect(page.getByRole("heading", { name: "No invoice confirmed yet" })).toBeVisible();
      const history = await (await page.request.get(`/api/v1/clients/${client.id}/invoices`)).json();
      expect(history.total).toBe(0);
      await page.getByRole("button", { name: "Retry finalization", exact: true }).click();
      await page.getByRole("button", { name: "Retry original request", exact: true }).click();
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.getByRole("button", { name: "Open invoice", exact: true }).click();
    await expect(page.getByRole("button", { name: "Download PDF", exact: true })).toBeVisible();
    const history = await (await page.request.get(`/api/v1/clients/${client.id}/invoices`)).json();
    expect(history.total).toBe(1);
    expect(history.items[0].invoice_number).toBe(nextNumber);
    if (committed) expect(history.items[0].id).toBe(originalInvoice);
    expect(keys).toHaveLength(committed ? 2 : 3);
    expect(new Set(keys).size).toBe(1);
  });
}

test("a session expiry during finalization returns to a read-only check after sign-in", async ({ page, context }) => {
  await login(page, "alice");
  const { client, draft } = await recoveryDraft(page);
  await page.getByRole("button", { name: "Review invoice", exact: true }).click();
  await context.clearCookies({ name: "merces-session" });
  await page.getByRole("button", { name: "Finalize invoice", exact: true }).click();
  await expect(page.getByText("Your session expired. Sign in to continue your invoice.")).toBeVisible();
  await signIn(page, "alice");
  await expect(page).toHaveURL(new RegExp(`/draft/${draft.id}$`));
  await expect(page.getByRole("heading", { name: "No invoice confirmed yet" })).toBeVisible();
  expect((await (await page.request.get(`/api/v1/clients/${client.id}/invoices`)).json()).total).toBe(0);
});

test("logout menu revokes this device or all Merces devices without affecting another account", async ({ browser }) => {
  const baseURL = process.env.MERCES_WEB_URL || "http://127.0.0.1:5173";
  const contexts = await Promise.all([browser.newContext({ baseURL }), browser.newContext({ baseURL }), browser.newContext({ baseURL })]);
  try {
    const [first, second, other] = await Promise.all(contexts.map((context) => context.newPage()));
    await login(first, "alice");
    await login(second, "alice");
    await login(other, "bob");
    await first.getByRole("link", { name: "Settings", exact: true }).click();
    await chooseOption(first.getByRole("combobox", { name: "Theme", exact: true }), "Dark");
    await first.getByRole("button", { name: "Save settings", exact: true }).click();
    await expect(first.locator("html")).toHaveAttribute("data-mantine-color-scheme", "dark");
    await expect(other.locator("html")).toHaveAttribute("data-mantine-color-scheme", "light");
    await first.getByRole("button", { name: "Log out", exact: true }).click();
    await expect(first.getByRole("menuitem", { name: "Log out of all devices", exact: true })).toBeVisible();
    await first.getByRole("menuitem", { name: "Log out", exact: true }).click();
    await expect(first).toHaveURL(/\/#\/$/);
    await expect(first.locator("html")).toHaveAttribute("data-mantine-color-scheme", "light");
    expect((await first.request.get("/api/v1/me")).status()).toBe(401);
    expect((await second.request.get("/api/v1/me")).status()).toBe(200);
    expect((await other.request.get("/api/v1/me")).status()).toBe(200);
    await login(first, "alice");
    await first.getByRole("button", { name: "Log out", exact: true }).click();
    await first.getByRole("menuitem", { name: "Log out of all devices", exact: true }).click();
    await expect(first).toHaveURL(/\/#\/$/);
    expect((await first.request.get("/api/v1/me")).status()).toBe(401);
    expect((await second.request.get("/api/v1/me")).status()).toBe(401);
    expect((await other.request.get("/api/v1/me")).status()).toBe(200);
    await second.reload();
    await expect(second.getByRole("button", { name: "Log out", exact: true })).not.toBeVisible();
    await login(first, "bob");
    await expect(first.locator("html")).toHaveAttribute("data-mantine-color-scheme", "light");
  } finally { await Promise.all(contexts.map((context) => context.close())); }
});

test("OIDC redirects, durable session, scoped data, CSRF and logout across tabs", async ({ page, context }) => {
  await login(page, "alice");
  await expect(page.getByRole("heading", { name: "Hello, Alice." })).toBeVisible();
  await expect(page.locator(".account-row strong")).toHaveText("Alice");
  await expect(page.locator(".account-row small")).toHaveText("alice@example.com");
  await page.reload();
  await expect(page.getByRole("heading", { name: "Hello, Alice." })).toBeVisible();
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
  await page.getByRole("menuitem", { name: "Log out", exact: true }).click();
  await expect(page).toHaveURL(/\/#\/$/);
  await expect(page.getByRole("button", { name: "Log out", exact: true })).not.toBeVisible();
  await expect(other.getByRole("button", { name: title, exact: true })).not.toBeVisible();
  expect((await page.request.get("/api/v1/me")).status()).toBe(401);
  await login(page, "bob");
  await expect(page.getByRole("heading", { name: "Hello, Bob." })).toBeVisible();
  await expect(page.locator(".account-row strong")).toHaveText("Bob");
  await expect(page.locator(".account-row small")).toHaveText("bob@example.com");
  await expect(page.locator(".account-row")).not.toContainText("Alice");
  const bob = await (await page.request.get("/api/v1/me")).json();
  expect(bob.id).not.toBe(me.id);
  await page.getByRole("link", { name: "Clients", exact: true }).click();
  await expect(page.getByRole("button", { name: title, exact: true })).not.toBeVisible();
  expect((await page.request.get(`/api/v1/clients/${client.id}`)).status()).toBe(404);
  await page.getByRole("button", { name: "Log out", exact: true }).click();
  await page.getByRole("menuitem", { name: "Log out", exact: true }).click();
  await expect(page).toHaveURL(/\/#\/$/);
  await login(page, "alice");
  expect((await (await page.request.get("/api/v1/me")).json()).id).toBe(me.id);
  await page.getByRole("link", { name: "Clients", exact: true }).click();
  await expect(page.getByRole("button", { name: title, exact: true })).toBeVisible();
  expect(await page.evaluate(() => Object.keys(localStorage))).toEqual([]);
});

test("personalized OIDC workspace supports the client and invoice lifecycle", async ({ page }) => {
  await login(page, "alice");
  await page.getByRole("link", { name: "Profile", exact: true }).click();
  const name = "Alice Independent Consulting and Design";
  await page.getByLabel("Your name").fill(name);
  await page.getByLabel("Display name", { exact: true }).fill("Alice Studio");
  await page.getByLabel("Address line 1").fill("12 Studio Road");
  await chooseOption(page.getByRole("combobox", { name: "State / Union territory", exact: true }), "Maharashtra");
  await chooseOption(page.getByRole("combobox", { name: "City", exact: true }), "Mumbai");
  await page.getByRole("button", { name: "Save billing profile", exact: true }).click();
  await expect(page.getByText("Billing and tax profiles saved.")).toBeVisible();
  await expect(page.locator(".account-row strong")).toHaveText(name);
  await page.getByRole("link", { name: "Home", exact: true }).click();
  await expect(page.getByRole("heading", { name: `Hello, ${name}.` })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 700 });
  await expect(page.locator(".mobile-account")).toHaveText(name);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.getByRole("button", { name: "Log out", exact: true }).click();
  await page.getByRole("menuitem", { name: "Log out", exact: true }).click();
  await expect(page.getByRole("link", { name: "Log in", exact: true })).toBeVisible();
  await login(page, "alice");
  await expect(page.getByRole("heading", { name: `Hello, ${name}.` })).toBeVisible();
  await page.setViewportSize({ width: 1440, height: 1000 });

  const title = `OIDC lifecycle ${Date.now()}`;
  await page.getByRole("link", { name: "Clients", exact: true }).click();
  await page.getByRole("button", { name: "+ New client", exact: true }).click();
  let dialog = page.getByRole("dialog");
  await dialog.getByLabel("Display name", { exact: true }).fill(title);
  await dialog.getByLabel("Address line 1").fill("8 Client Road");
  await chooseOption(dialog.getByRole("combobox", { name: "State / Union territory", exact: true }), "Maharashtra");
  await chooseOption(dialog.getByRole("combobox", { name: "City", exact: true }), "Mumbai");
  await dialog.getByRole("button", { name: "Save client", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await page.getByRole("button", { name: title, exact: true }).click();
  for (const action of ["Archive client", "Restore client"]) {
    await page.getByRole("button", { name: action, exact: true }).first().click();
    await page.getByRole("dialog").getByRole("button", { name: action, exact: true }).click();
    await expect(page.getByText(action.startsWith("Archive") ? "archived" : "active", { exact: true })).toBeVisible();
  }
  await page.getByRole("button", { name: "+ Create invoice", exact: true }).click();
  await page.getByLabel("Description", { exact: true }).fill("Consulting");
  await page.getByLabel("Rate", { exact: true }).fill("250");
  await expect(page.getByRole("status")).toHaveText("Saved");
  await page.getByRole("button", { name: "Review invoice", exact: true }).click();
  await page.getByRole("button", { name: "Finalize invoice", exact: true }).click();
  dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: /Invoice \d+/ })).toBeVisible();
  await expect(dialog.getByRole("button", { name: /Delete/ })).toHaveCount(0);
  const download = page.waitForEvent("download");
  await dialog.getByRole("button", { name: "Download PDF", exact: true }).click();
  expect((await download).suggestedFilename()).toMatch(/invoice-\d+\.pdf/);
  await dialog.getByRole("button", { name: "Mark paid", exact: true }).click();
  await page.getByRole("dialog").last().getByRole("button", { name: "Confirm payment", exact: true }).click();
  await expect(dialog.getByText("Paid", { exact: true })).toBeVisible();
  await dialog.getByRole("button", { name: "Mark unpaid", exact: true }).click();
  await page.getByRole("dialog").last().getByRole("button", { name: "Mark unpaid", exact: true }).click();
  await expect(dialog.getByText("Unpaid", { exact: true })).toBeVisible();
  await dialog.getByRole("button", { name: "Create new from this", exact: true }).click();
  await page.getByRole("button", { name: "Delete draft", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete draft", exact: true }).click();
  await expect(page).toHaveURL(/\/invoices$/);
  await page.getByRole("link", { name: "Clients", exact: true }).click();
  await page.getByRole("button", { name: title, exact: true }).click();
  await expect(page.getByRole("button", { name: "Delete unused client", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Archive client", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Archive client", exact: true }).click();
  await expect(page.getByText("archived", { exact: true })).toBeVisible();
  await expect(page.locator(".client-information")).toContainText("1 invoices");

  await page.getByRole("link", { name: "Clients", exact: true }).click();
  await page.getByRole("button", { name: "+ New client", exact: true }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("Display name").fill(`${title} unused`);
  await dialog.getByRole("button", { name: "Save client", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await page.getByRole("button", { name: `${title} unused`, exact: true }).click();
  await page.getByRole("button", { name: "Delete unused client", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete client", exact: true }).click();
  await expect(page).toHaveURL(/\/clients$/);
  await expect(page.getByRole("button", { name: `${title} unused`, exact: true })).toHaveCount(0);

  await page.getByRole("link", { name: "Profile", exact: true }).click();
  await page.getByLabel("Your name").fill("Alice");
  await page.getByRole("button", { name: "Save billing profile", exact: true }).click();
  await expect(page.locator(".account-row strong")).toHaveText("Alice");
});
