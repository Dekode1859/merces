import { chooseOption } from "./select";
import { test, expect, type Page } from "@playwright/test";
import { calculate } from "../src/invoice-model";
import { validateAuth } from "../src/auth-model";
import { money } from "../src/format";
import { resolve } from "node:path";
const evidence = (name: string) =>
  resolve(import.meta.dirname, "../../output", name);
const localMode = process.env.MERCES_LOCAL_TEST === "1";
const desktopOnboarding = process.env.MERCES_DESKTOP_TEST === "1";

// Run only against a dedicated development test workspace.
test.beforeAll(async ({ request }) => {
  expect(
    (
      await request.patch("/api/v1/settings", {
        data: {
                locale: "en-IN",
          date_format: "DD/MM/YYYY",
          timezone: "Asia/Kolkata",
        },
      })
    ).ok(),
  ).toBeTruthy();
});

async function enter(page: Page) {
  await page.goto(localMode ? "/" : "/#/signup");
  if (!localMode) {
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await expect(page).toHaveURL(/\/otp$/);
    await page.getByRole("button", { name: "Continue to workspace" }).click();
  }
  await expect(page.getByRole("heading", { name: /^Hello/ })).toBeVisible();
}
async function createClient(page: Page, name: string) {
  await page.getByRole("link", { name: "Clients", exact: true }).click();
  await page.getByRole("button", { name: "+ New client", exact: true }).click();
  const form = page.getByRole("dialog");
  await form.getByLabel("Display name").fill(name);
  await form.getByLabel("Email", { exact: true }).fill("accounts@example.com");
  await form.getByLabel("Address line 1").fill("8 Example Road");
  await chooseOption(form.getByRole("combobox", { name: "State / Union territory", exact: true }), "Maharashtra");
  await chooseOption(form.getByRole("combobox", { name: "City", exact: true }), "Mumbai");
  await form.getByRole("button", { name: "Save client", exact: true }).click();
  await expect(form).not.toBeVisible();
  await page.getByLabel("Search clients", { exact: true }).fill(name);
  await page.getByRole("button", { name: name, exact: true }).click();
}

test("decimal calculations and auth checks remain implemented", () => {
  expect(money("999999999999999999.99")).toContain(".99");
  expect(validateAuth("", "")).toMatchObject({
    email: expect.any(String),
    password: expect.any(String),
  });
  expect(
    validateAuth("a@example.com", "a-long-password", "different", "12"),
  ).toMatchObject({
    confirmation: expect.any(String),
    otp: expect.any(String),
  });
  expect(
    validateAuth(
      "a@example.com",
      "a-long-password",
      "a-long-password",
      "123456",
    ),
  ).toEqual({});
  const lines = [
    {
      description: "Hourly",
      billing_mode: "hours" as const,
      quantity_value: "1.25",
      unit_rate: "123.4567",
    },
  ];
  expect(calculate(lines, { enabled: false }).total).toBe("154.32");
  expect(
    calculate([{ quantity_value: "1", unit_rate: "0.0050" }], {
      enabled: false,
    }).total,
  ).toBe("0.01");
  expect(
    calculate([{ quantity_value: "2.5", unit_rate: "400" }], {
      enabled: true,
      rate: "18",
    }),
  ).toMatchObject({ subtotal: "1000.00", tax: "180.00", total: "1180.00" });
  expect(
    calculate([{ quantity_value: "2.5", unit_rate: "400" }], {
      enabled: true,
      rate: "18",
      reverse_charge: true,
    }).total,
  ).toBe("1000.00");
});

test("workspace entry, profile, client, invoice, PDF and payment over real API", async ({
  page,
  request,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  if (!localMode) {
    await page.goto("/#/invoices");
    await expect(page).toHaveURL(/\/login$/);
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Your work. Your invoice. All in order." })).toBeVisible();
  }
  await enter(page);
  if (localMode) {
    await expect(page).toHaveURL(/\/home$/);
    await expect(page.getByRole("button", { name: "Log out" })).toHaveCount(0);
    expect(await page.evaluate(() => sessionStorage.getItem("merces-session"))).toBeNull();
  }
  const onboarding = page.getByRole("dialog", { name: "Set up your billing profile" });
  if (desktopOnboarding) {
    expect((await request.get("/api/v1/issuer-profile")).status()).toBe(404);
    await expect(onboarding).toBeVisible();
    await onboarding.getByRole("button", { name: "Set up later" }).click();
    await expect(onboarding).not.toBeVisible();
    await page.getByRole("link", { name: "Profile", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Your profile" })).toBeVisible();
    await page.getByRole("link", { name: "Home", exact: true }).click();
    await expect(onboarding).not.toBeVisible();
    await page.reload();
    await expect(onboarding).toBeVisible();
  } else {
    await page.getByRole("link", { name: "Profile", exact: true }).click();
  }
  const profile = desktopOnboarding ? onboarding : page;
  await profile.getByLabel("Your name").fill("Alex");
  await profile.getByLabel("Display name").fill("Independent Studio");
  await profile.getByLabel("Address line 1").fill("12 Studio Road");
  await chooseOption(profile.getByRole("combobox", { name: "State / Union territory", exact: true }), "Maharashtra");
  await chooseOption(profile.getByRole("combobox", { name: "City", exact: true }), "Mumbai");
  await profile.getByRole("button", { name: "Save billing profile", exact: true }).click();
  if (desktopOnboarding) {
    await expect(onboarding).not.toBeVisible();
    await expect(page.getByRole("heading", { name: "Hello, Alex." })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("heading", { name: "Hello, Alex." })).toBeVisible();
    await expect(onboarding).not.toBeVisible();

    // An older, unnamed billing profile should open with its saved details intact.
    expect((await request.patch("/api/v1/issuer-profile", { data: { display_name: "" } })).ok()).toBeTruthy();
    await page.reload();
    await expect(onboarding.getByLabel("Your name")).toHaveValue("Alex");
    await expect(onboarding.getByLabel("Address line 1")).toHaveValue("12 Studio Road");
    await onboarding.getByLabel("Display name").fill("Studio Alex");
    await onboarding.getByRole("button", { name: "Save billing profile", exact: true }).click();
    await expect(onboarding).not.toBeVisible();
  } else {
    await expect(page.getByText("Billing and tax profiles saved.")).toBeVisible();
  }
  await expect(page.locator(".account-row strong")).toHaveText("Alex");
  const name = `Acme ${Date.now()}`;
  await createClient(page, name);
  await page
    .getByRole("button", { name: "+ Create invoice", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "New invoice", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("combobox", { name: "Client", exact: true }),
  ).toHaveText(name);
  await page
    .getByLabel("Description", { exact: true })
    .fill("Design consultation");
  await chooseOption(page.getByRole("combobox", { name: "Billing mode 1", exact: true }), "Hours");
  await page.getByLabel("Hours", { exact: true }).fill("1.25");
  await page.getByLabel("Rate", { exact: true }).fill("123.4567");
  await expect(page.getByRole("status")).toHaveText("Saved");
  const draftUrl = page.url();
  await page.reload();
  await expect(page.getByLabel("Description", { exact: true })).toHaveValue(
    "Design consultation",
  );
  await page.getByRole("button", { name: "Review invoice" }).click();
  const finalized = page.waitForResponse((response) =>
    response.url().endsWith("/finalize") && response.request().method() === "POST"
  );
  await page
    .getByRole("button", { name: "Finalize invoice", exact: true })
    .click();
  const preview = page.getByRole("dialog");
  await expect(
    preview.getByRole("heading", { name: /Invoice \d+/ }),
  ).toBeVisible();
  await expect(preview.getByText("₹154.32").first()).toBeVisible();
  expect((await (await finalized).json()).invoice.issuer_snapshot).toMatchObject({
    name: desktopOnboarding ? "Studio Alex" : "Independent Studio",
    address: { line1: "12 Studio Road", city: "Mumbai" },
  });
  const download = page.waitForEvent("download");
  await preview.getByRole("button", { name: "Download PDF" }).click();
  const pdf = await download;
  expect(pdf.suggestedFilename()).toMatch(/invoice-\d+\.pdf/);
  if (!localMode) await pdf.saveAs(evidence("frontend-invoice.pdf"));
  expect(await pdf.failure()).toBeNull();
  await preview.getByRole("button", { name: "Mark paid", exact: true }).click();
  const payment = page.getByRole("dialog").last();
  await expect(payment.getByLabel("Payment date")).not.toHaveValue("");
  await payment.getByRole("button", { name: "Confirm payment" }).click();
  await expect(preview.getByText("Paid", { exact: true })).toBeVisible();
  await preview.getByRole("button", { name: "Create new from this" }).click();
  await expect(page).toHaveURL(/\/draft\//);
  expect(page.url()).not.toBe(draftUrl);
  await expect(page.getByLabel("Description", { exact: true })).toHaveValue(
    "Design consultation",
  );
  await page.getByRole("button", { name: "Delete draft", exact: true }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Delete draft", exact: true })
    .click();
  await expect(page).toHaveURL(/\/invoices$/);
  await page.getByRole("link", { name: "Home", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Hello, Alex." })).toBeVisible();
  await chooseOption(page.getByRole("combobox", { name: "KPI date range", exact: true }), "Last month");
  await expect(page.getByRole("combobox", { name: "Invoice list date range", exact: true })).toHaveValue("This month");
  await chooseOption(page.getByRole("combobox", { name: "Invoice list date range", exact: true }), "All dates");
  await expect(page.getByRole("combobox", { name: "KPI date range", exact: true })).toHaveValue("Last month");
  await page.reload();
  await expect(page).toHaveURL(/\/home$/);
  await expect(
    page.getByRole("link", { name: "Log in", exact: true }),
  ).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("client archive/restore and confirmed deletion preserve independent records", async ({
  page,
}) => {
  await enter(page);
  const name = `Unused ${Date.now()}`;
  await createClient(page, name);
  await page
    .getByRole("button", { name: "Archive client", exact: true })
    .click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Archive client", exact: true })
    .click();
  await expect(page.getByText("archived", { exact: true })).toBeVisible();
  await page
    .getByRole("button", { name: "Restore client", exact: true })
    .first()
    .click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Restore client", exact: true })
    .click();
  await expect(page.getByText("active", { exact: true })).toBeVisible();
  await page
    .getByRole("button", { name: "Delete unused client", exact: true })
    .click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Cancel" })
    .click();
  await expect(page.getByRole("heading", { name })).toBeVisible();
  await page
    .getByRole("button", { name: "Delete unused client", exact: true })
    .click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Delete client", exact: true })
    .click();
  await expect(page).toHaveURL(/\/clients$/);
  await expect(page.getByRole("button", { name, exact: true })).toHaveCount(0);
});

test("revision conflict retains edits and requires an explicit overlapping choice", async ({
  page,
  request,
}) => {
  await enter(page);
  const created = await (await request.post("/api/v1/drafts", { data: {} })).json();
  await page.goto(`/#/draft/${created.id}`);
  await expect(page).toHaveURL(/\/draft\//);
  await expect(page.getByLabel("Notes", { exact: true })).toBeVisible();
  const id = page.url().split("/").at(-1);
  const original = await (await request.get(`/api/v1/drafts/${id}`)).json();
  expect(
    (
      await request.patch(`/api/v1/drafts/${id}`, {
        data: { expected_revision: original.revision, notes: "Other tab" },
      })
    ).ok(),
  ).toBeTruthy();
  await page.getByLabel("Notes", { exact: true }).fill("My local edits");
  await expect(
    page.getByRole("dialog", { name: "This draft changed elsewhere" }),
  ).toBeVisible();
  await page
    .getByRole("dialog")
    .getByText("Your edits", { exact: true })
    .click();
  await expect(page.getByRole("dialog").locator("pre").first()).toContainText(
    "My local edits",
  );
  await page.getByRole("button", { name: "Keep my edits & save" }).click();
  await expect(page.getByRole("status")).toHaveText("Saved");
  const saved = await (await request.get(`/api/v1/drafts/${id}`)).json();
  expect(saved.notes).toBe("My local edits");
});

test("mobile layout, long client names, modal focus and empty auth remain usable", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  if (!localMode) {
    await page.goto("/");
    await expect(page.getByRole("link", { name: "Sign up", exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
    await page.screenshot({ path: evidence("landing-mobile.png"), fullPage: true });
  }
  await enter(page);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
  await expect(
    page.getByText("Services billed", { exact: true }),
  ).toBeVisible();
  await expect(page.locator(".loading")).toHaveCount(0);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
  if (!localMode) await page.screenshot({ path: evidence("home-mobile.png"), fullPage: true });
  await page.locator("tbody .table-link").first().click();
  await expect(
    page.getByRole("dialog").getByRole("button", { name: "Download PDF" }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Close invoice preview" })
    .click();
  await page.getByRole("link", { name: "Clients", exact: true }).click();
  await page.getByRole("button", { name: "+ New client" }).click();
  const dialog = page.getByRole("dialog");
  await dialog
    .getByLabel("Display name")
    .fill(
      "A very long international independent professional practice and consultancy name",
    );
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
  if (!localMode) await page.screenshot({
    path: evidence("client-form-mobile.png"),
    fullPage: true,
  });
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
});

test("GST validation, decimal totals and invoice-only overrides follow the API contract", async ({
  page,
  request,
}) => {
  await enter(page);
  await page.getByRole("link", { name: "Profile", exact: true }).click();
  await page.getByLabel("GST registered", { exact: true }).check();
  await page.getByLabel("GSTIN", { exact: true }).fill("27ABCDE1234F1Z5");
  await page.getByLabel("Default GST rate (%)").fill("18");
  await page
    .getByRole("button", { name: "Save billing profile", exact: true })
    .click();
  await expect(page.getByText("Billing and tax profiles saved.")).toBeVisible();
  await createClient(page, `GST Client ${Date.now()}`);
  await page.getByRole("button", { name: "+ Create invoice" }).click();
  await expect(
    page.getByRole("heading", { name: "New invoice", exact: true }),
  ).toBeVisible();
  await expect(page.getByLabel("Include GST")).toBeChecked();
  await page
    .getByLabel("Description", { exact: true })
    .fill("Professional services");
  await page.getByLabel("Rate", { exact: true }).fill("1000");
  await page.getByRole("button", { name: "Review invoice" }).click();
  await expect(page.getByRole("button", { name: "Finalize invoice", exact: true })).toBeDisabled();
  await expect(page.getByRole("dialog").getByRole("alert")).toContainText("SAC");
  await page.getByRole("button", { name: "Fix invoice details", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByLabel("SAC code")).toHaveAttribute(
    "aria-invalid",
    "true",
  );
  await expect(page.getByLabel("Place of supply (state code)")).toHaveAttribute(
    "aria-invalid",
    "true",
  );
  await page.getByLabel("SAC code").fill("998311");
  await page.getByLabel("Place of supply (state code)").fill("27");
  await page
    .getByLabel("Email", { exact: true })
    .fill("invoice-only@example.com");
  await expect(page.getByRole("status")).toHaveText("Saved");
  const id = page.url().split("/").at(-1);
  const draft = await (await request.get(`/api/v1/drafts/${id}`)).json();
  const client = await (
    await request.get(`/api/v1/clients/${draft.client_id}`)
  ).json();
  expect(client.contact.email).toBe("accounts@example.com");
  await page.getByRole("button", { name: "Review invoice" }).click();
  await page
    .getByRole("button", { name: "Finalize invoice", exact: true })
    .click();
  const preview = page.getByRole("dialog");
  await expect(preview.getByText("₹1,180.00")).toBeVisible();
  await expect(preview.getByText("invoice-only@example.com")).toBeVisible();
  await expect(preview.getByText("₹90.00")).toHaveCount(2);
  await preview.getByRole("button", { name: "Close invoice preview" }).click();
  // Leave shared local test account defaults ready for the remaining scenarios.
  expect(
    (await request.put("/api/v1/tax-profile", { data: {} })).ok(),
  ).toBeTruthy();
});

test("network interruption retains edits, reconnects and merges non-overlapping changes", async ({
  page,
  request,
  context,
}) => {
  await enter(page);
  const created = await (await request.post("/api/v1/drafts", { data: {} })).json();
  await page.goto(`/#/draft/${created.id}`);
  await expect(page.getByLabel("Notes", { exact: true })).toBeVisible();
  const id = page.url().split("/").at(-1);
  const draft = await (await request.get(`/api/v1/drafts/${id}`)).json();
  await context.setOffline(true);
  await page
    .getByLabel("Notes", { exact: true })
    .fill("Retained while offline");
  await expect(page.getByRole("status")).toHaveText("Not saved");
  expect(
    (
      await request.patch(`/api/v1/drafts/${id}`, {
        data: { expected_revision: draft.revision, due_date: "2026-12-01" },
      })
    ).ok(),
  ).toBeTruthy();
  await context.setOffline(false);
  await expect(page.getByRole("status")).toHaveText("Saved");
  await expect(page.getByLabel("Notes", { exact: true })).toHaveValue(
    "Retained while offline",
  );
  await expect(page.getByLabel("Due date")).toHaveValue("2026-12-01");
  const saved = await (await request.get(`/api/v1/drafts/${id}`)).json();
  expect(saved.notes).toBe("Retained while offline");
  expect(saved.due_date).toBe("2026-12-01");
});

test("lost finalization response retries with one stable key and produces one invoice", async ({
  page,
  request,
}) => {
  await enter(page);
  await createClient(page, `Retry Client ${Date.now()}`);
  await page.getByRole("button", { name: "+ Create invoice" }).click();
  await page
    .getByLabel("Description", { exact: true })
    .fill("Retry safe service");
  await page.getByLabel("Rate", { exact: true }).fill("250");
  await expect(page.getByRole("status")).toHaveText("Saved");
  const before = await (await request.get("/api/v1/invoices")).json();
  const keys: string[] = [];
  await page.route("**/drafts/*/finalize", async (route) => {
    keys.push(route.request().headers()["idempotency-key"]);
    const response = await route.fetch();
    if (keys.length <= 2) await route.abort("failed");
    else await route.fulfill({ response });
  });
  await page.getByRole("button", { name: "Review invoice" }).click();
  await page
    .getByRole("button", { name: "Finalize invoice", exact: true })
    .click();
  await expect(page.getByText(/Finalization status is unknown/)).toBeVisible();
  if (localMode) {
    await page.reload();
    await expect(page.getByRole("heading", { name: /Invoice \d+ was issued/ })).toBeVisible();
    await page.getByRole("button", { name: "Open invoice", exact: true }).click();
  } else {
    await page.getByRole("button", { name: "Retry finalization" }).click();
  }
  await expect(
    page.getByRole("dialog").getByRole("button", { name: "Download PDF" }),
  ).toBeVisible();
  const after = await (await request.get("/api/v1/invoices")).json();
  expect(after.total).toBe(before.total + 1);
  expect(keys).toHaveLength(localMode ? 2 : 3);
  expect(new Set(keys).size).toBe(1);
});

test("branding upload, display, removal and settings persist through public screens", async ({
  page,
}) => {
  await enter(page);
  await page.getByRole("link", { name: "Profile", exact: true }).click();
  const image = Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a21cAAAAASUVORK5CYII=",
    "base64",
  );
  await page
    .locator("#logo")
    .setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: image });
  await expect(page.getByAltText("logo", { exact: true })).toBeVisible();
  await page
    .getByRole("button", { name: "Save billing profile", exact: true })
    .click();
  await expect(page.getByText("Billing and tax profiles saved.")).toBeVisible();
  await page.reload();
  await expect(page.getByAltText("logo", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Remove logo", exact: true }).click();
  await expect(page.getByText("Image removed.")).toBeVisible();
  await expect(page.getByAltText("logo", { exact: true })).toHaveCount(0);
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await chooseOption(page
    .getByRole("combobox", { name: "Date format", exact: true }), "YYYY-MM-DD");
  await page
    .getByRole("button", { name: "Save settings", exact: true })
    .click();
  await expect(page.getByText("Settings saved.")).toBeVisible();
  await page.reload();
  await expect(
    page.getByRole("combobox", { name: "Currency", exact: true }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("combobox", { name: "Date format", exact: true }),
  ).toHaveValue("YYYY-MM-DD");
  await page.getByRole("link", { name: "Invoices", exact: true }).click();
  await expect(page.locator("tbody").first()).toContainText(
    /\d{4}-\d{2}-\d{2}/,
  );
});

test("an unavailable API is visible and never replaced by a successful local write", async ({
  page,
}) => {
  await page.route("**/api/**", (route) => route.abort("failed"));
  await page.goto(localMode ? "/" : "/#/signup");
  if (!localMode) {
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await page.getByRole("button", { name: "Continue to workspace" }).click();
  }
  await expect(page.getByRole("alert").first()).toContainText(
    "Cannot reach the invoice API",
  );
  await expect(page.getByRole("button", { name: "+ New invoice" })).toHaveCount(0);
  await expect(page).toHaveURL(/\/home$/);
  await expect(page.getByRole("alert").first()).toContainText(
    "Cannot reach the invoice API",
  );
  await expect(page.getByText("No invoices in this view")).toHaveCount(0);
  await page.unroute("**/api/**");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("heading", { name: /^Hello/ })).toBeVisible();
});

test("creating a client inside the editor selects it and master updates require confirmation", async ({
  page,
  request,
}) => {
  await enter(page);
  await page.getByRole("button", { name: "+ New invoice" }).click();
  await page.getByRole("button", { name: "+ New client", exact: true }).click();
  const form = page.getByRole("dialog");
  const name = `Inline Client ${Date.now()}`;
  await form.getByLabel("Display name").fill(name);
  await form.getByLabel("Email", { exact: true }).fill("stored@example.com");
  await form.getByLabel("Address line 1").fill("5 Saved Road");
  await chooseOption(form.getByRole("combobox", { name: "State / Union territory", exact: true }), "Maharashtra");
  await chooseOption(form.getByRole("combobox", { name: "City", exact: true }), "Mumbai");
  await form.getByRole("button", { name: "Save client", exact: true }).click();
  await expect(form).toHaveCount(0);
  await expect(
    page.getByRole("combobox", { name: "Client", exact: true }),
  ).toHaveText(name);
  await page
    .getByLabel("Email", { exact: true })
    .fill("updated@example.com");
  await expect(page.getByRole("status")).toHaveText("Saved");
  const draftId = page.url().split("/").at(-1);
  const draft = await (await request.get(`/api/v1/drafts/${draftId}`)).json();
  expect(
    (await (await request.get(`/api/v1/clients/${draft.client_id}`)).json())
      .contact.email,
  ).toBe("stored@example.com");
  await page
    .getByRole("button", { name: "Save these changes to client" })
    .click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Save to client", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(
    (await (await request.get(`/api/v1/clients/${draft.client_id}`)).json())
      .contact.email,
  ).toBe("updated@example.com");
});

import { developmentToken } from "../development-auth";

test("local authentication resolves and renews signed sessions without a static expiring token", async () => {
  let clock = 1000000,
    calls = 0;
  const resolver = developmentToken(
    "http://127.0.0.1:8000",
    "server-only-credential",
    async (_url, init) => {
      expect(new Headers(init?.headers).get("Authorization")).toBe(
        "Bearer server-only-credential",
      );
      calls++;
      return new Response(
        JSON.stringify({
          access_token: `signed-session-${calls}`,
          expires_at: clock / 1000 + 300,
        }),
        { status: 200 },
      );
    },
    () => clock,
  );
  expect(await resolver()).toBe("signed-session-1");
  expect(await resolver()).toBe("signed-session-1");
  expect(calls).toBe(1);
  clock += 280000;
  expect(await resolver()).toBe("signed-session-2");
  clock += 86400000;
  expect(await resolver()).toBe("signed-session-3");
  expect(calls).toBe(3);
});

test("authentication service failures do not fall back to an unauthenticated call", async () => {
  let calls = 0;
  const resolver = developmentToken(
    "http://127.0.0.1:8000",
    "server-only-credential",
    async () => {
      calls++;
      return new Response("{}", { status: 503 });
    },
  );
  await expect(resolver()).rejects.toThrow(
    "Authentication service is unavailable",
  );
  await expect(resolver()).rejects.toThrow(
    "Authentication service is unavailable",
  );
  expect(calls).toBe(2);
});

test("the development gateway preserves invalid tokens and rejects cross-origin credential use", async ({
  request,
}) => {
  expect(
    (
      await request.get("/api/v1/me", {
        headers: { Authorization: "Bearer invalid" },
      })
    ).status(),
  ).toBe(401);
  expect(
    (
      await request.post("/api/v1/drafts", {
        headers: { Origin: "https://unrelated.example" },
        data: {},
      })
    ).status(),
  ).toBe(403);
});
