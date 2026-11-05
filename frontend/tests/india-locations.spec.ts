import { test, expect } from "@playwright/test";

for (const width of [1440, 390]) {
  test(`profile state and city stay consistent at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/#/signup");
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await page.getByRole("button", { name: "Continue to workspace" }).click();
    await page.getByRole("link", { name: "Profile", exact: true }).click();
    const state = page.getByRole("combobox", { name: "State / Union territory", exact: true });
    const city = page.getByRole("combobox", { name: "City", exact: true });
    await expect(state).toBeEnabled();
    await state.selectOption("");
    await city.selectOption("");
    await city.selectOption({ label: "Mumbai — Maharashtra" });
    await expect(state).toHaveValue("Maharashtra");
    await expect(city).toHaveValue(JSON.stringify(["Maharashtra", "Mumbai"]));
    await expect(city.locator("option").filter({ hasText: /^Chennai$/ })).toHaveCount(0);
    await state.selectOption("Tamil Nadu");
    await expect(city).toHaveValue("");
    await expect(city.locator("option").filter({ hasText: /^Mumbai$/ })).toHaveCount(0);
    await city.selectOption({ label: "Chennai" });
    await expect(state).toHaveValue("Tamil Nadu");
    await state.selectOption("");
    await expect(city).toHaveValue("");
    await city.selectOption({ label: "Chennai — Tamil Nadu" });
    await page.getByLabel("Display name", { exact: true }).fill("India Location Studio");
    await page.getByRole("button", { name: "Save billing profile", exact: true }).click();
    await expect(page.getByRole("status")).toHaveText("Billing and tax profiles saved.");
    await page.reload();
    await expect(state).toHaveValue("Tamil Nadu");
    await expect(city).toHaveValue(JSON.stringify(["Tamil Nadu", "Chennai"]));
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
}

test("location load failures allow retry without resetting profile edits or saved locations", async ({ page, request }) => {
  await request.put("/api/v1/issuer-profile", { data: {
    display_name: "Existing practice",
    billing_address: { city: "Existing locality", state: "Existing state", country: "IN" },
  } });
  await page.route("**/api/v1/locations/india", (route) => route.fulfill({ status: 503, json: {
    code: "UNAVAILABLE", message: "Locations are unavailable.",
  } }));
  await page.addInitScript(() => sessionStorage.setItem("merces-session", "active"));
  await page.goto("/#/profile");
  await expect(page.getByRole("alert")).toContainText("Locations are unavailable.");
  const name = page.getByLabel("Display name", { exact: true });
  await name.fill("Keep my edits");
  const city = page.getByRole("combobox", { name: "City", exact: true });
  await expect(city).toHaveValue(JSON.stringify(["Existing state", "Existing locality"]));
  await page.unroute("**/api/v1/locations/india");
  await page.getByRole("button", { name: "Try again", exact: true }).click();
  await expect(city).toBeEnabled();
  await expect(name).toHaveValue("Keep my edits");
  await expect(city).toHaveValue(JSON.stringify(["Existing state", "Existing locality"]));
  await page.getByRole("combobox", { name: "State / Union territory", exact: true }).selectOption("Maharashtra");
  await expect(city).toHaveValue("");
});
