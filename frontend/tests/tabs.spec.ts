import { chooseOption } from "./select";
import { test, expect, type APIRequestContext } from "@playwright/test";

async function fixture(request: APIRequestContext) {
  const name = `Tab regression ${Date.now()}`;
  const address = {
    line1: "12 Test Road",
    city: "Delhi",
    state: "Delhi",
    country: "IN",
  };
  expect(
    (
      await request.put("/api/v1/issuer-profile", {
        data: { display_name: "Tab test studio", billing_address: address },
      })
    ).ok(),
  ).toBeTruthy();
  expect(
    (await request.put("/api/v1/tax-profile", { data: {} })).ok(),
  ).toBeTruthy();
  const created = await request.post("/api/v1/clients", {
    data: { display_name: name, billing_address: address },
  });
  expect(created.status()).toBe(201);
  const client = await created.json();
  const data = {
    client_id: client.id,
    line_items: [
      {
        description: "Switching regression service",
        quantity_value: "1",
        unit_rate: "100",
      },
    ],
  };
  const createdDraft = await request.post("/api/v1/drafts", { data });
  expect(createdDraft.status()).toBe(201);
  const draft = await createdDraft.json();
  const issued = await request.post(`/api/v1/drafts/${draft.id}/finalize`, {
    headers: { "Idempotency-Key": crypto.randomUUID() },
    data: { expected_revision: draft.revision },
  });
  expect(issued.status()).toBe(201);
  expect((await request.post("/api/v1/drafts", { data })).status()).toBe(201);
  return client;
}

for (const route of ["home", "invoices"]) {
  test(`${route}: Drafts → Generated renders repeatedly without a refresh or crash`, async ({
    page,
    request,
  }) => {
    const client = await fixture(request);
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.addInitScript(() =>
      sessionStorage.setItem("merces-session", "active"),
    );
    await page.goto(`/#/${route}`);
    await expect(page).toHaveTitle("merces");
    await expect(
      page.getByRole("link", { name: "merces", exact: true }),
    ).toBeVisible();
    await page.getByLabel("Search invoices").fill(client.display_name);
    await expect(
      page.getByRole("tab", { name: "Generated", exact: true }),
    ).toHaveAttribute("aria-selected", "true");
    await expect(
      page
        .locator("tbody")
        .getByRole("button", { name: client.display_name, exact: true }),
    ).toBeVisible();
    for (let iteration = 0; iteration < 3; iteration++) {
      await page.getByRole("tab", { name: "Drafts", exact: true }).click();
      await expect(
        page
          .locator(".draft-list")
          .getByText(client.display_name, { exact: true }),
      ).toBeVisible();
      await page.getByRole("tab", { name: "Generated", exact: true }).click();
      await expect(
        page
          .locator("tbody")
          .getByRole("button", { name: client.display_name, exact: true }),
      ).toBeVisible();
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    }
    await page.getByRole("tab", { name: "Drafts", exact: true }).click();
    await page.getByRole("tab", { name: "Generated", exact: true }).click();
    await expect(
      page
        .locator("tbody")
        .getByRole("button", { name: client.display_name, exact: true }),
    ).toBeVisible();
    expect(errors).toEqual([]);
    await expect(page).toHaveURL(new RegExp(`/${route}$`));
  });
}

test("client history remains usable when its filters and page context change", async ({
  page,
  request,
}) => {
  const client = await fixture(request);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript(() =>
    sessionStorage.setItem("merces-session", "active"),
  );
  await page.goto(`/#/clients/${client.id}`);
  await expect(
    page.getByRole("heading", { name: client.display_name, exact: true }),
  ).toBeVisible();
  await expect(
    page
      .locator("tbody")
      .getByRole("button", { name: client.display_name, exact: true }),
  ).toBeVisible();
  await chooseOption(page
    .getByRole("combobox", { name: "Client payment status", exact: true }), "Paid");
  await expect(
    page.getByText("No invoices in this view", { exact: true }),
  ).toBeVisible();
  await chooseOption(page
    .getByRole("combobox", { name: "Client payment status", exact: true }), "All payment states");
  await expect(
    page
      .locator("tbody")
      .getByRole("button", { name: client.display_name, exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Invoices", exact: true }).click();
  await page.getByLabel("Search invoices").fill(client.display_name);
  await page.getByRole("tab", { name: "Drafts", exact: true }).click();
  await expect(
    page.locator(".draft-list").getByText(client.display_name, { exact: true }),
  ).toBeVisible();
  await page.getByRole("tab", { name: "Generated", exact: true }).click();
  await expect(
    page
      .locator("tbody")
      .getByRole("button", { name: client.display_name, exact: true }),
  ).toBeVisible();
  expect(errors).toEqual([]);
});
