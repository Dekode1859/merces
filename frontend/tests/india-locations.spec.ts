import { chooseOption } from "./select";
import { test, expect } from "@playwright/test";

for (const width of [1440, 390]) {
  test(`all locations are reachable by scrolling without typing at ${width}px`, async ({ page, request }) => {
    const states: Array<{ name: string; cities: string[] }> = await (await request.get("/api/v1/locations/india")).json();
    await page.setViewportSize({ width, height: 900 });
    await page.addInitScript(() => sessionStorage.setItem("merces-session", "active"));
    await page.goto("/#/profile");
    const state = page.getByRole("combobox", { name: "State / Union territory", exact: true });
    const city = page.getByRole("combobox", { name: "City", exact: true });
    await expect(state).toBeEnabled();
    await chooseOption(state, "All states / union territories");
    await chooseOption(city, "No city selected");
    await state.click();
    const stateList = page.getByRole("listbox", { name: "State / Union territory", exact: true });
    await expect(stateList.getByRole("option")).toHaveCount(states.length + 1);
    await stateList.hover();
    await page.mouse.wheel(0, 1000000);
    await expect(stateList.getByRole("option", { name: "West Bengal", exact: true })).toBeInViewport();
    await stateList.getByRole("option", { name: "West Bengal", exact: true }).click();
    await expect(state).toHaveValue("West Bengal");
    await chooseOption(state, "All states / union territories");
    await city.click();
    const cityList = page.getByRole("listbox", { name: "City", exact: true });
    await expect(cityList.getByRole("option")).toHaveCount(states.reduce((count, item) => count + item.cities.length, 1));
    await cityList.hover();
    await page.mouse.wheel(0, 1000000);
    const lastCity = cityList.getByRole("option").last();
    await expect(lastCity).toBeInViewport();
    const label = await lastCity.innerText();
    expect(label).toMatch(/^Z/);
    await lastCity.click();
    await expect(city).toHaveValue(label.split(" — ")[0]);
    await expect(state).toHaveValue(label.split(" — ")[1]);
  });
}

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
    await chooseOption(state, "All states / union territories");
    await chooseOption(city, "No city selected");
    await chooseOption(city, "Mumbai — Maharashtra");
    await expect(state).toHaveValue("Maharashtra");
    await expect(city).toHaveValue("Mumbai");
    await city.fill("Chennai");
    await expect(page.getByRole("option", { name: "Chennai", exact: true })).toHaveCount(0);
    await expect(page.getByText("No matching cities", { exact: true })).toBeVisible();
    await city.press("Escape");
    await chooseOption(state, "Tamil Nadu");
    await expect(city).toHaveValue("");
    await city.fill("Mumbai");
    await expect(page.getByRole("option", { name: "Mumbai", exact: true })).toHaveCount(0);
    await expect(page.getByText("No matching cities", { exact: true })).toBeVisible();
    await city.press("Escape");
    await chooseOption(city, "Chennai");
    await expect(state).toHaveValue("Tamil Nadu");
    await chooseOption(state, "All states / union territories");
    await expect(city).toHaveValue("");
    await chooseOption(city, "Chennai — Tamil Nadu");
    await page.getByLabel("Display name", { exact: true }).fill("India Location Studio");
    await page.getByRole("button", { name: "Save billing profile", exact: true }).click();
    await expect(page.getByRole("status")).toHaveText("Billing and tax profiles saved.");
    await page.reload();
    await expect(state).toHaveValue("Tamil Nadu");
    await expect(city).toHaveValue("Chennai");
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
  await expect(city).toHaveValue("Existing locality (saved)");
  await page.unroute("**/api/v1/locations/india");
  await page.getByRole("button", { name: "Try again", exact: true }).click();
  await expect(city).toBeEnabled();
  await expect(name).toHaveValue("Keep my edits");
  await expect(city).toHaveValue("Existing locality (saved)");
  await chooseOption(page.getByRole("combobox", { name: "State / Union territory", exact: true }), "Maharashtra");
  await expect(city).toHaveValue("");
});
