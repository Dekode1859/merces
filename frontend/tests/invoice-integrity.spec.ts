import { test, expect, type APIRequestContext, type Page } from "@playwright/test";
import { chooseOption } from "./select";

async function seed(request: APIRequestContext) {
  const address = { line1: "12 Test Road", line2: "Suite 24", city: "Mumbai", state: "Maharashtra", postal_code: "400001", country: "IN" };
  expect((await request.put("/api/v1/issuer-profile", { data: {
    display_name: "Original seller", legal_name: "Seller legal identity", billing_address: address,
    contact: { email: "seller@example.com", phone: "1112223333" }, payment_details: { upi_id: "seller@upi" },
  } })).ok()).toBeTruthy();
  expect((await request.put("/api/v1/tax-profile", { data: { pan: "ABCDE1234F" } })).ok()).toBeTruthy();
  const client = await (await request.post("/api/v1/clients", { data: {
    display_name: `Integrity client ${Date.now()}`, legal_name: "Client legal identity", billing_address: address,
    contact: { email: "client@example.com", phone: "9998887777" }, tax_info: { pan: "FGHIJ5678K" },
  } })).json();
  const draft = await (await request.post("/api/v1/drafts", { data: {
    client_id: client.id, line_items: [{ description: "Consultation", quantity_value: "1", unit_rate: "100" }],
    overrides: { "client.contact.email": "invoice@example.com" },
  } })).json();
  return { client, draft };
}

async function open(page: Page, id: string) {
  await page.addInitScript(() => sessionStorage.setItem("merces-session", "active"));
  await page.goto(`/#/draft/${id}`);
  await expect(page.getByLabel("Description", { exact: true })).toHaveValue("Consultation");
}

for (const width of [1440, 390]) {
  for (const missing of [true, false]) test(`${missing ? "missing" : "incomplete"} billing setup blocks issuance and returns to the draft at ${width}px`, async ({ page, request }) => {
    const { draft } = await seed(request);
    await page.setViewportSize({ width, height: 900 });
    let absent = missing;
    if (missing) {
      // Substitute absent profile reads; setup writes and issuance use the real API.
      await page.route(`**/drafts/${draft.id}`, async (route) => {
        const response = await route.fetch();
        const body = await response.json();
        await route.fulfill({ response, json: absent ? { ...body, resolved_issuer: null, finalization_errors: [...body.finalization_errors, { path: "issuer_profile_id", code: "REQUIRED", message: "Set up the seller profile." }] } : body });
      });
      await page.route("**/issuer-profile", async (route) => {
        if (route.request().method() === "GET" && absent)
          await route.fulfill({ status: 404, json: { code: "ISSUER_PROFILE_NOT_FOUND", message: "Billing profile is not set up." } });
        else {
          const response = await route.fetch();
          if (route.request().method() === "PUT" && response.ok()) absent = false;
          await route.fulfill({ response });
        }
      });
      await page.route("**/tax-profile", async (route) => {
        if (route.request().method() === "GET" && absent)
          await route.fulfill({ status: 404, json: { code: "TAX_PROFILE_NOT_FOUND", message: "Tax profile is not set up." } });
        else await route.continue();
      });
    } else expect((await request.put("/api/v1/issuer-profile", { data: { display_name: "Incomplete seller" } })).ok()).toBeTruthy();
    let finalizeRequests = 0;
    page.on("request", (request) => { if (request.url().endsWith("/finalize")) finalizeRequests++; });
    await open(page, draft.id);
    await page.getByRole("button", { name: "Review invoice", exact: false }).click();
    const review = page.getByRole("dialog");
    await expect(review.getByRole("button", { name: "Finalize invoice", exact: true })).toBeDisabled();
    await expect(review.getByRole("alert")).toContainText("Complete your billing profile");
    expect(finalizeRequests).toBe(0);
    await review.getByRole("button", { name: "Complete billing profile", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/profile\\?draft=${draft.id}$`));
    await page.getByLabel("Display name", { exact: true }).fill("Completed billing studio");
    await page.getByRole("button", { name: "Save and continue invoice", exact: true }).click();
    await expect(page.getByLabel("Address line 1", { exact: true })).toHaveAttribute("aria-invalid", "true");
    await page.getByLabel("Address line 1", { exact: true }).fill("12 Studio Road");
    await chooseOption(page.getByRole("combobox", { name: "State / Union territory", exact: true }), "Maharashtra");
    await chooseOption(page.getByRole("combobox", { name: "City", exact: true }), "Mumbai");
    await page.getByRole("button", { name: "Save and continue invoice", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/draft/${draft.id}$`));
    await expect(page.getByLabel("Description", { exact: true })).toHaveValue("Consultation");
    await page.getByRole("button", { name: "Review invoice", exact: false }).click();
    await expect(review.getByRole("button", { name: "Finalize invoice", exact: true })).toBeEnabled();
    await review.getByRole("button", { name: "Finalize invoice", exact: true }).click();
    await expect(page.getByRole("button", { name: "Download PDF", exact: true })).toBeVisible();
    expect(finalizeRequests).toBe(1);
  });
}

test("a late billing validation rejection opens setup for the same draft", async ({ page, request }) => {
  const { draft } = await seed(request);
  await open(page, draft.id);
  await page.getByRole("button", { name: "Review invoice", exact: false }).click();
  await page.route("**/drafts/*/finalize", (route) => route.fulfill({ status: 422, json: {
    code: "FINALIZATION_BLOCKED", message: "Complete the invoice's required fields.",
    errors: [{ path: "issuer.billing_address.line1", code: "REQUIRED", message: "Enter the billing address." }],
  } }));
  await page.getByRole("button", { name: "Finalize invoice", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/profile\\?draft=${draft.id}$`));
  await expect(page.getByRole("button", { name: "Save and continue invoice", exact: true })).toBeVisible();
});

test("non-GST finalization is available without a saved tax profile", async ({ page, request }) => {
  const { draft } = await seed(request);
  await open(page, draft.id);
  await page.route("**/tax-profile", (route) => route.fulfill({ status: 404, json: {
    code: "TAX_PROFILE_NOT_FOUND", message: "Tax profile is not set up.",
  } }));
  await page.getByRole("button", { name: "Review invoice", exact: false }).click();
  await expect(page.getByRole("button", { name: "Finalize invoice", exact: true })).toBeEnabled();
  await expect(page.getByRole("dialog").getByRole("alert")).toHaveCount(0);
  await page.getByRole("button", { name: "Finalize invoice", exact: true }).click();
  await expect(page.getByRole("button", { name: "Download PDF", exact: true })).toBeVisible();
});

for (const field of [
  { label: "Description", invalid: "", valid: "Consultation", message: "description" },
  { label: "Quantity", invalid: "0", valid: "1", message: "quantity / hours" },
  { label: "Rate", invalid: "", valid: "0", message: "rate" },
  { label: "Due date", invalid: "2026-11-04", valid: "2026-11-05", message: "due date" },
]) test(`review blocks invalid ${field.label} before any issuance request`, async ({ page, request }) => {
  const { draft } = await seed(request);
  await open(page, draft.id);
  await page.getByLabel("Issue date", { exact: true }).fill("2026-11-05");
  await page.getByLabel(field.label, { exact: true }).fill(field.invalid);
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByRole("status")).toHaveText("Saved");
  let commands = 0;
  page.on("request", (request) => { if (request.url().endsWith("/finalize")) commands++; });
  await page.getByRole("button", { name: "Review invoice", exact: false }).click();
  await expect(page.getByRole("button", { name: "Finalize invoice", exact: true })).toBeDisabled();
  await expect(page.getByRole("dialog").getByRole("alert")).toContainText(field.message);
  expect(commands).toBe(0);
  await page.getByRole("button", { name: "Fix invoice details", exact: true }).click();
  await expect(page.getByLabel(field.label, { exact: true })).toHaveAttribute("aria-invalid", "true");
  await page.getByLabel(field.label, { exact: true }).fill(field.valid);
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByRole("status")).toHaveText("Saved");
  await page.getByRole("button", { name: "Review invoice", exact: false }).click();
  await expect(page.getByRole("button", { name: "Finalize invoice", exact: true })).toBeEnabled();
});

test("unregistered users can explicitly turn off GST instead of entering a GSTIN", async ({ page, request }) => {
  const { draft } = await seed(request);
  await open(page, draft.id);
  await page.getByLabel("Include GST", { exact: true }).check();
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByRole("status")).toHaveText("Saved");
  await page.getByRole("button", { name: "Review invoice", exact: false }).click();
  await expect(page.getByRole("button", { name: "Finalize invoice", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: "Use non-GST invoice", exact: true }).click();
  await expect(page.getByLabel("Include GST", { exact: true })).not.toBeChecked();
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByRole("status")).toHaveText("Saved");
  await page.getByRole("button", { name: "Review invoice", exact: false }).click();
  await expect(page.getByRole("button", { name: "Finalize invoice", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "Finalize invoice", exact: true }).click();
  await expect(page.getByRole("button", { name: "Download PDF", exact: true })).toBeVisible();
});

for (const failure of [
  { name: "storage failures", status: 503, body: JSON.stringify({ code: "DATABASE_UNAVAILABLE", message: "Storage response was lost." }) },
  { name: "unreadable success responses", status: 200, body: '{"invoice":' },
]) test(`ambiguous ${failure.name} keep the exact finalization command until confirmed`, async ({ page, request }) => {
  const { draft } = await seed(request);
  await open(page, draft.id);
  await page.getByRole("button", { name: "Review invoice", exact: false }).click();
  const commands: Array<{ key: string; body: string | null }> = [];
  await page.route("**/drafts/*/finalize", async (route) => {
    commands.push({ key: route.request().headers()["idempotency-key"], body: route.request().postData() });
    if (commands.length === 1) expect((await route.fetch()).status()).toBe(201);
    if (commands.length <= 2) await route.fulfill({ status: failure.status, contentType: "application/json", body: failure.body });
    else await route.continue();
  });
  await page.getByRole("button", { name: "Finalize invoice", exact: true }).click();
  await expect(page.getByText(/Finalization status is unknown/)).toBeVisible();
  await page.getByRole("button", { name: "Check finalization", exact: true }).click();
  await expect(page.getByRole("button", { name: "Download PDF", exact: true })).toBeVisible();
  expect(commands).toHaveLength(3);
  expect(new Set(commands.map((command) => JSON.stringify(command))).size).toBe(1);
});

test("autosave and review show current master values while preserving explicit overrides", async ({ page, request }) => {
  const { client, draft } = await seed(request);
  await open(page, draft.id);
  await expect(page.getByLabel("Display name", { exact: true })).toHaveValue(client.display_name);
  await request.patch(`/api/v1/clients/${client.id}`, { data: { display_name: "Updated during editing" } });
  await page.getByLabel("Notes", { exact: true }).fill("Trigger autosave");
  await expect(page.getByLabel("Display name", { exact: true })).toHaveValue("Updated during editing");
  await expect(page.getByLabel("Email", { exact: true })).toHaveValue("invoice@example.com");
  await request.patch(`/api/v1/clients/${client.id}`, { data: { display_name: "Updated before review" } });
  await page.getByRole("button", { name: "Review invoice", exact: false }).click();
  const review = page.getByRole("dialog");
  await expect(review.getByText("Updated before review", { exact: true })).toBeVisible();
  await expect(review).toContainText("invoice@example.com");
  await review.getByRole("button", { name: "Finalize invoice", exact: true }).click();
  await expect(page.locator(".invoice-document")).toContainText("Updated before review");
  await expect(page.locator(".invoice-document")).toContainText("invoice@example.com");
});

test("billing setup resumes the same draft and invoice-only seller edits stay independent", async ({ page, request }) => {
  const { draft, client } = await seed(request);
  await open(page, draft.id);
  await page.locator(".billing-details summary").click();
  await page.getByRole("button", { name: "Edit seller for this invoice", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Display name", { exact: true }).fill("Invoice-only seller");
  await dialog.getByLabel("UPI ID", { exact: true }).fill("invoice@upi");
  await dialog.getByRole("button", { name: "Done", exact: true }).click();
  const replacement = await (await request.post("/api/v1/clients", { data: {
    display_name: `Replacement client ${Date.now()}`, billing_address: client.billing_address,
  } })).json();
  await page.getByRole("combobox", { name: "Client", exact: true }).click();
  await page.getByRole("combobox", { name: "Search clients", exact: true }).fill(replacement.display_name);
  await page.getByRole("option", { name: replacement.display_name, exact: true }).click();
  await page.getByRole("button", { name: "Edit billing profile", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/profile\\?draft=${draft.id}$`));
  await expect(page.getByLabel("Display name", { exact: true })).toHaveValue("Original seller");
  await page.getByLabel("Your name", { exact: true }).fill("Test professional");
  await page.getByLabel("Display name", { exact: true }).fill("Updated master seller");
  await page.getByRole("button", { name: "Save and continue invoice", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/draft/${draft.id}$`));
  await expect(page.getByRole("combobox", { name: "Client", exact: true })).toHaveText(replacement.display_name);
  await expect(page.getByLabel("Description", { exact: true })).toHaveValue("Consultation");
  await page.getByRole("button", { name: "Review invoice", exact: false }).click();
  await expect(page.getByRole("dialog").getByText("Invoice-only seller", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Finalize invoice", exact: true }).click();
  await expect(page.locator(".invoice-document")).toContainText("invoice@upi");
  expect((await (await request.get("/api/v1/issuer-profile")).json()).payment_details.upi_id).toBe("seller@upi");
});

test("invalid invoice-only client fields receive inline API errors", async ({ page, request }) => {
  const { draft } = await seed(request);
  await open(page, draft.id);
  const email = page.getByLabel("Email", { exact: true });
  await email.fill("invalid-email");
  await expect(email).toHaveAttribute("aria-invalid", "true");
  const describedBy = (await email.getAttribute("aria-describedby"))!.split(" ");
  await expect(page.locator(`[id="${describedBy.find((id) => id.endsWith("-error"))}"]`)).toContainText("email address");
  await expect(email).toHaveValue("invalid-email");
});

for (const width of [1440, 390]) test(`preview includes saved particulars and adapts at ${width}px`, async ({ page, request }) => {
  const { draft } = await seed(request);
  const response = await request.post(`/api/v1/drafts/${draft.id}/finalize`, { headers: { "Idempotency-Key": crypto.randomUUID() }, data: { expected_revision: draft.revision } });
  expect(response.status()).toBe(201);
  const invoice = (await response.json()).invoice;
  expect(invoice.currency).toBe("INR");
  await page.setViewportSize({ width, height: 760 });
  await page.addInitScript(() => sessionStorage.setItem("merces-session", "active"));
  await page.goto("/#/invoices");
  await page.getByLabel("Search invoices", { exact: true }).fill(invoice.client_snapshot.name);
  await page.getByRole("button", { name: invoice.client_snapshot.name, exact: true }).click();
  const document = page.locator(".invoice-document");
  for (const text of ["Seller legal identity", "Client legal identity", "Suite 24", "400001", "1112223333", "9998887777", "ABCDE1234F", "FGHIJ5678K"])
    await expect(document).toContainText(text);
  const bounds = await page.locator(".invoice-preview").boundingBox();
  expect(bounds).not.toBeNull();
  expect(Math.abs(bounds!.x + bounds!.width - width)).toBeLessThan(2);
  expect(Math.abs(bounds!.width - (width === 1440 ? (1440 - 220) / 2 : width))).toBeLessThan(2);
  await page.getByRole("button", { name: "Close invoice preview", exact: true }).click();
  await expect(document).not.toBeVisible();
});
