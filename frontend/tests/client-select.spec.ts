import { resolve } from "node:path";
import { test, expect } from "@playwright/test";

for (const viewport of [
  { width: 1440, height: 1000 },
  { width: 390, height: 650 },
]) {
  test(`client dropdown searches, selects and preserves saved choices at ${viewport.width}px`, async ({
    page,
    request,
  }) => {
    const suffix = `${Date.now()}-${viewport.width}`;
    const make = async (name: string) => {
      const response = await request.post("/api/v1/clients", {
        data: {
          display_name: `${name} ${suffix}`,
          contact: { email: "accounts@example.com" },
        },
      });
      expect(response.status()).toBe(201);
      return response.json();
    };
    const alpha = await make("Acme Alpha"),
      beta = await make("Acme Beta");
    const archived = await make("Acme Archived");
    expect(
      (await request.post(`/api/v1/clients/${archived.id}/archive`)).ok(),
    ).toBeTruthy();
    const response = await request.post("/api/v1/drafts", {
      data: { client_id: alpha.id },
    });
    expect(response.status()).toBe(201);
    const draft = await response.json();
    await page.setViewportSize(viewport);
    await page.addInitScript(() =>
      sessionStorage.setItem("merces-session", "active"),
    );
    await page.goto(`/#/draft/${draft.id}`);
    const client = page.getByRole("combobox", { name: "Client", exact: true });
    await expect(client).toHaveText(alpha.display_name);
    await expect(page.getByLabel("Find a client", { exact: true })).toHaveCount(
      0,
    );
    await client.click();
    const dropdown = page.getByRole("dialog", { name: "Choose client" });
    const search = dropdown.getByRole("combobox", {
      name: "Search clients",
      exact: true,
    });
    await expect(search).toBeFocused();
    await search.fill(suffix);
    await expect(dropdown.getByRole("option")).toHaveCount(2);
    await expect(
      dropdown.getByText(archived.display_name, { exact: true }),
    ).toHaveCount(0);
    await search.fill("No matching client exists " + suffix);
    await expect(
      dropdown.getByText("No clients found", { exact: true }),
    ).toBeVisible();
    expect(
      (await (await request.get(`/api/v1/drafts/${draft.id}`)).json())
        .client_id,
    ).toBe(alpha.id);
    await search.fill(beta.display_name);
    await expect(dropdown.getByRole("option")).toHaveCount(1);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBeTruthy();
    await page.screenshot({
      path: resolve(
        import.meta.dirname,
        "../../output",
        `client-select-${viewport.width}.png`,
      ),
      fullPage: false,
    });
    await search.press("ArrowDown");
    await search.press("Enter");
    await expect(dropdown).toHaveCount(0);
    await expect(client).toHaveText(beta.display_name);
    await expect(client).toBeFocused();
    await expect(page.getByRole("status")).toHaveText("Saved");
    expect(
      (await (await request.get(`/api/v1/drafts/${draft.id}`)).json())
        .client_id,
    ).toBe(beta.id);
    await page.reload();
    await expect(client).toHaveText(beta.display_name);
    await client.click();
    await search.fill(alpha.display_name);
    await search.press("Escape");
    await expect(dropdown).toHaveCount(0);
    await expect(client).toHaveText(beta.display_name);
    await client.click();
    await search.fill(alpha.display_name);
    await dropdown
      .getByRole("option")
      .filter({ hasText: alpha.display_name })
      .click();
    await expect(client).toHaveText(alpha.display_name);
    await expect(page.getByRole("status")).toHaveText("Saved");
    await client.click();
    await page
      .getByRole("heading", { name: "New invoice", exact: true })
      .click();
    await expect(dropdown).toHaveCount(0);
    await client.click();
    await dropdown
      .getByRole("button", { name: "Clear selection", exact: true })
      .click();
    await expect(client).toHaveText("Select a client");
    await expect(page.getByRole("status")).toHaveText("Saved");
    expect(
      (await (await request.get(`/api/v1/drafts/${draft.id}`)).json())
        .client_id,
    ).toBeNull();
  });
}

test("client search failure offers retry inside the dropdown", async ({
  page,
  request,
}) => {
  const response = await request.post("/api/v1/drafts", { data: {} });
  expect(response.status()).toBe(201);
  const draft = await response.json();
  await page.addInitScript(() =>
    sessionStorage.setItem("merces-session", "active"),
  );
  await page.goto(`/#/draft/${draft.id}`);
  let fail = true;
  await page.route("**/api/v1/clients?**", async (route) => {
    if (fail) {
      fail = false;
      await route.abort("failed");
    } else await route.continue();
  });
  await page.getByRole("combobox", { name: "Client", exact: true }).click();
  const dropdown = page.getByRole("dialog", { name: "Choose client" });
  await expect(dropdown.getByRole("alert")).toBeVisible();
  await expect(dropdown.getByText("No clients found")).toHaveCount(0);
  await dropdown
    .getByRole("button", { name: "Try again", exact: true })
    .click();
  await expect(dropdown.getByRole("option").first()).toBeVisible();
  await expect(dropdown.getByRole("alert")).toHaveCount(0);
  const search = dropdown.getByRole("combobox", { name: "Search clients", exact: true });
  await search.focus();
  // The results scroller participates in the tab order only when it overflows.
  for (let step = 0; step < 3 && await dropdown.count(); step++) {
    await page.keyboard.press("Tab");
  }
  await expect(dropdown).toHaveCount(0);
  await expect(page.getByRole("combobox", { name: "Client", exact: true })).not.toBeFocused();
});
