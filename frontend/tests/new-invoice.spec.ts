import { chooseOption } from "./select";
import { test, expect, type Page } from "@playwright/test";

async function enter(page: Page) {
  await page.addInitScript(() => sessionStorage.setItem("merces-session", "active"));
  await page.goto("/#/home");
  await page.getByRole("button", { name: "+ New invoice", exact: true }).click();
  await expect(page.getByRole("heading", { name: "New invoice", exact: true })).toBeVisible();
}

for (const width of [1440, 390]) test(`billing overview precedes client entry and new client belongs to its information section at ${width}px`, async ({ page, request }) => {
  const name = "Independent professional practice and consulting studio";
  await request.put("/api/v1/issuer-profile", { data: {
    display_name: name, legal_name: "Example Professional", contact: { email: "seller@example.com", phone: "1234567890" },
    billing_address: { line1: "12 Practice Road", city: "Mumbai", state: "Maharashtra", country: "IN" },
    payment_details: { upi_id: "practice@upi" },
  } });
  await request.put("/api/v1/tax-profile", { data: { pan: "ABCDE1234F" } });
  await page.setViewportSize({ width, height: 900 });
  await enter(page);
  const billing = page.locator(".billing-details");
  await expect(billing).not.toHaveAttribute("open", "");
  await expect(page.locator(".editor-form > section").first()).toContainText("Billing profile");
  await expect(billing.locator("summary")).toContainText(name);
  await billing.locator("summary").click();
  for (const text of ["12 Practice Road", "seller@example.com", "1234567890", "ABCDE1234F", "practice@upi"])
    await expect(billing).toContainText(text);
  const client = page.locator(".client-details");
  await expect(client.getByLabel("Display name", { exact: true })).toHaveCount(0);
  await expect(page.locator(".invoice-client-select").getByRole("button", { name: "+ New client", exact: true })).toHaveCount(0);
  await client.locator("summary").click();
  await expect(client).not.toHaveAttribute("open", "");
  const newClient = page.locator(".client-information-section").getByRole("button", { name: "+ New client", exact: true });
  await expect(newClient).toBeVisible();
  const headingBounds = (await client.locator("summary").boundingBox())!;
  const buttonBounds = (await newClient.boundingBox())!;
  expect(Math.abs(headingBounds.y + headingBounds.height / 2 - buttonBounds.y - buttonBounds.height / 2)).toBeLessThan(2);
  await newClient.click();
  const dialog = page.getByRole("dialog");
  const clientName = `New client from information ${Date.now()}`;
  await dialog.getByLabel("Display name", { exact: true }).fill(clientName);
  await dialog.getByRole("button", { name: "Save client", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(page.getByRole("combobox", { name: "Client", exact: true })).toHaveText(clientName);
  await expect(client).toHaveAttribute("open", "");
  await expect(client.getByLabel("Display name", { exact: true })).toHaveValue(clientName);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("a missing billing profile is visible before opening its disclosure", async ({ page }) => {
  await page.route("**/issuer-profile", (route) => route.fulfill({ status: 404, json: { code: "ISSUER_PROFILE_NOT_FOUND", message: "Set up billing profile." } }));
  await enter(page);
  const billing = page.locator(".billing-details");
  await expect(billing).not.toHaveAttribute("open", "");
  await expect(billing.locator("summary")).toContainText("Missing billing profile");
  await billing.locator("summary").click();
  await expect(billing.getByRole("button", { name: "Set up billing profile", exact: true })).toBeVisible();
});

test("untouched invoices never write a draft, even after ten seconds or adding blank rows", async ({ page, request }) => {
  const before = await (await request.get("/api/v1/drafts")).json();
  const writes: string[] = [];
  page.on("request", (request) => {
    if (["POST", "PATCH", "DELETE"].includes(request.method()) && request.url().includes("/drafts")) writes.push(request.url());
  });
  await enter(page);
  await expect(page.getByLabel("Description", { exact: true })).toHaveCount(1);
  await expect(page.getByLabel("Description", { exact: true })).toHaveValue("");
  await expect(page.getByRole("button", { name: "Save draft", exact: true })).toBeDisabled();
  await page.clock.install();
  await page.getByLabel("Notes", { exact: true }).fill("A temporary edit");
  await page.getByLabel("Notes", { exact: true }).fill("");
  await page.clock.fastForward(11000);
  await expect(page.getByRole("button", { name: "Save draft", exact: true })).toBeDisabled();
  await page.clock.fastForward(11000);
  await page.getByRole("button", { name: "+ Add service", exact: true }).click();
  await page.clock.fastForward(11000);
  await expect(page.getByRole("button", { name: "Save draft", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: "← Invoices", exact: true }).click();
  await expect(page).toHaveURL(/\/invoices$/);
  expect(writes).toEqual([]);
  expect((await (await request.get("/api/v1/drafts")).json()).total).toBe(before.total);
  expect(await page.evaluate(() => Object.keys(localStorage))).toEqual([]);
});

test("meaningful edits wait five seconds, create one draft, and survive reload", async ({ page, request }) => {
  const before = await (await request.get("/api/v1/drafts")).json();
  const posts: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && /\/drafts$/.test(request.url())) posts.push(request.url());
  });
  await enter(page);
  await page.clock.install();
  await page.clock.pauseAt(new Date());
  await page.getByLabel("Notes", { exact: true }).fill("An intentional draft");
  await page.clock.fastForward(4900);
  expect(posts).toEqual([]);
  await page.clock.fastForward(101);
  await expect(page.getByRole("status")).toHaveText("Saved");
  await expect(page).toHaveURL(/\/draft\/(?!new)[^/]+$/);
  expect(posts).toHaveLength(1);
  expect((await (await request.get("/api/v1/drafts")).json()).total).toBe(before.total + 1);
  await page.reload();
  await expect(page.getByLabel("Notes", { exact: true })).toHaveValue("An intentional draft");
});

test("explicit save persists immediately and client details populate in an open section", async ({ page, request }) => {
  const client = await (await request.post("/api/v1/clients", { data: {
    display_name: `Invoice client ${Date.now()}`, legal_name: "Client legal name",
    contact: { name: "Billing contact", email: "billing@example.com", phone: "1234567890" },
    billing_address: { line1: "12 Client Road", line2: "Floor 2", city: "Mumbai", state: "Maharashtra", postal_code: "400001", country: "IN" },
    tax_info: { pan: "ABCDE1234F", gstin: "27ABCDE1234F1Z5" },
  } })).json();
  await page.addInitScript(() => sessionStorage.setItem("merces-session", "active"));
  await page.goto(`/#/draft/new?client=${client.id}`);
  const details = page.locator("details").filter({ has: page.getByText("Client information", { exact: true }) });
  await expect(details).toHaveAttribute("open", "");
  for (const [label, value] of [["Display name", client.display_name], ["Email", "billing@example.com"], ["City", "Mumbai"], ["PAN", "ABCDE1234F"]])
    await expect(label === "City" ? page.getByRole("combobox", { name: label, exact: true }) : page.getByLabel(label, { exact: true })).toHaveValue(value);
  await page.getByLabel("Email", { exact: true }).fill("invoice@example.com");
  await page.getByLabel("PAN", { exact: true }).fill("");
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByRole("status")).toHaveText("Saved");
  expect((await (await request.get(`/api/v1/clients/${client.id}`)).json()).contact.email).toBe("billing@example.com");
  await page.reload();
  await expect(page.getByLabel("Email", { exact: true })).toHaveValue("invoice@example.com");
  await expect(page.getByLabel("PAN", { exact: true })).toHaveValue("");
  await page.getByText("Client information", { exact: true }).click();
  await expect(details).not.toHaveAttribute("open", "");
  await page.getByRole("button", { name: "+ Add service", exact: true }).click();
  await expect(details).not.toHaveAttribute("open", "");
});

test("edits made during the first save remain in the same editor and draft", async ({ page, request }) => {
  await enter(page);
  let release!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  let creates = 0;
  await page.route("**/api/v1/drafts", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    creates++;
    const response = await route.fetch();
    await gate;
    await route.fulfill({ response });
  });
  await page.getByLabel("Notes", { exact: true }).fill("First version");
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByRole("status")).toHaveText("Saving…");
  await page.getByLabel("Notes", { exact: true }).fill("Latest edits while saving");
  release();
  await expect(page).toHaveURL(/\/draft\/(?!new)[^/]+$/);
  await expect(page.getByLabel("Notes", { exact: true })).toHaveValue("Latest edits while saving");
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByRole("status")).toHaveText("Saved");
  const id = page.url().split("/").at(-1);
  expect((await (await request.get(`/api/v1/drafts/${id}`)).json()).notes).toBe("Latest edits while saving");
  expect(creates).toBe(1);
});

test("shared client form keeps location pairs consistent in creation, editing and invoice overrides", async ({ page, request }) => {
  const base = await (await request.post("/api/v1/clients", { data: { display_name: "Existing client" } })).json();
  await page.addInitScript(() => sessionStorage.setItem("merces-session", "active"));
  await page.goto(`/#/draft/new?client=${base.id}`);
  await expect(page.getByLabel("Display name", { exact: true })).toHaveValue(base.display_name);
  await page.getByRole("button", { name: "+ New client", exact: true }).click();
  const form = page.getByRole("dialog", { name: "New client", exact: true });
  const ids = await page.locator("[id]").evaluateAll((elements) => elements.map((element) => element.id));
  expect(new Set(ids).size).toBe(ids.length);
  const name = `Shared client ${Date.now()}`;
  await form.getByLabel("Display name", { exact: true }).fill(name);
  await chooseOption(form.getByRole("combobox", { name: "State / Union territory", exact: true }), "Maharashtra");
  await chooseOption(form.getByRole("combobox", { name: "City", exact: true }), "Mumbai");
  await form.getByRole("button", { name: "Save client", exact: true }).click();
  await expect(form).toHaveCount(0);
  await expect(page.getByLabel("Display name", { exact: true })).toHaveValue(name);
  await chooseOption(page.getByRole("combobox", { name: "State / Union territory", exact: true }), "Karnataka");
  await expect(page.getByRole("combobox", { name: "City", exact: true })).toHaveValue("");
  await chooseOption(page.getByRole("combobox", { name: "City", exact: true }), "Bengaluru");
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByRole("status")).toHaveText("Saved");
  const draft = await (await request.get(`/api/v1/drafts/${page.url().split("/").at(-1)}`)).json();
  expect(draft.resolved_client.billing_address).toMatchObject({ state: "Karnataka", city: "Bengaluru" });
  expect((await (await request.get(`/api/v1/clients/${draft.client_id}`)).json()).billing_address).toMatchObject({ state: "Maharashtra", city: "Mumbai" });
  await page.getByRole("link", { name: "Clients", exact: true }).click();
  await page.getByLabel("Search clients", { exact: true }).fill(name);
  await page.getByRole("button", { name, exact: true }).click();
  await page.getByRole("button", { name: "Edit client", exact: true }).click();
  const edit = page.getByRole("dialog", { name: "Edit client", exact: true });
  await expect(edit.getByRole("combobox", { name: "City", exact: true })).toHaveValue("Mumbai");
  await chooseOption(edit.getByRole("combobox", { name: "City", exact: true }), "Pune");
  await edit.getByRole("button", { name: "Save client", exact: true }).click();
  await expect(edit).toHaveCount(0);
  expect((await (await request.get(`/api/v1/clients/${draft.client_id}`)).json()).billing_address.city).toBe("Pune");
});
