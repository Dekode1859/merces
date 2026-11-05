import { test, expect } from "@playwright/test";

for (const width of [1440, 390]) {
  test(`profile errors stay beside fields and corrected values save at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/#/signup");
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await page.getByRole("button", { name: "Continue to workspace" }).click();
    await page.getByRole("link", { name: "Profile", exact: true }).click();
    await page.getByLabel("Display name", { exact: true }).fill("Validation Studio");
    await page.getByLabel("GST registered", { exact: true }).check();
    const pan = page.getByLabel("PAN", { exact: true });
    const gstin = page.getByLabel("GSTIN", { exact: true });
    const rate = page.getByLabel("Default GST rate (%)", { exact: true });
    const save = page.getByRole("button", { name: "Save billing profile", exact: true });
    await pan.fill("wrong");
    await pan.blur();
    await expect(pan).toHaveAttribute("aria-invalid", "true");
    await expect(page.getByLabel("PAN", { exact: true }).locator("..").locator(".error-text")).toContainText("ABCDE1234F");
    await gstin.fill("wrong");
    await gstin.blur();
    await expect(page.getByLabel("GSTIN", { exact: true }).locator("..").locator(".error-text")).toContainText("15-character GSTIN");
    await rate.fill("101");
    await rate.blur();
    await expect(rate).toHaveAttribute("aria-invalid", "true");
    const writes: string[] = [];
    page.on("request", (request) => {
      if (["PATCH", "PUT"].includes(request.method())) writes.push(request.url());
    });
    await save.click();
    await expect(pan).toBeFocused();
    expect(writes).toEqual([]);
    await expect(page.getByRole("status")).toBeEmpty();
    await expect(page.getByRole("button", { name: "Try again", exact: true })).toHaveCount(0);
    await pan.fill("ABCDE1234F");
    await gstin.fill("27ABCDE1234F1Z5");
    await rate.fill("18");
    await expect(pan).toHaveAttribute("aria-invalid", "false");
    await expect(gstin).toHaveAttribute("aria-invalid", "false");
    await expect(rate).toHaveAttribute("aria-invalid", "false");

    await page.route("**/api/v1/tax-profile", (route) => route.request().method() === "PUT"
      ? route.fulfill({ status: 422, json: {
        code: "VALIDATION_ERROR", message: "Correct the invalid fields.",
        errors: [{ path: "gst.gstin", message: "Check this GSTIN and save again." }],
      } }) : route.continue());
    await save.click();
    await expect(page.getByLabel("GSTIN", { exact: true }).locator("..").locator(".error-text")).toHaveText("Check this GSTIN and save again.");
    await expect(gstin).toBeFocused();
    await expect(page.getByRole("status")).toBeEmpty();
    await expect(page.getByRole("button", { name: "Try again", exact: true })).toHaveCount(0);
    await expect(pan).toHaveValue("ABCDE1234F");
    await page.unroute("**/api/v1/tax-profile");
    await gstin.fill("07ABCDE1234F1Z5");
    await save.click();
    await expect(page.getByRole("status")).toHaveText("Billing and tax profiles saved.");
    await page.reload();
    await expect(pan).toHaveValue("ABCDE1234F");
    await expect(gstin).toHaveValue("07ABCDE1234F1Z5");
    await expect(rate).toHaveValue("18");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    const country = page.getByLabel("Country code", { exact: true });
    await country.fill("India");
    await country.blur();
    await expect(page.getByLabel("Country code", { exact: true }).locator("..").locator(".error-text")).toContainText("two-letter uppercase country code");
    await country.fill("IN");
    await expect(country).toHaveAttribute("aria-invalid", "false");
    await page.route("**/api/v1/tax-profile", (route) => route.request().method() === "PUT"
      ? route.fulfill({ status: 503, json: { code: "DATABASE_UNAVAILABLE", message: "Database is unavailable. Save again when connected." } })
      : route.continue());
    await save.click();
    await expect(page.getByRole("alert")).toContainText("Database is unavailable");
    await expect(page.getByRole("status")).toBeEmpty();
    await expect(page.getByRole("button", { name: "Try again", exact: true })).toHaveCount(0);
    await expect(gstin).toHaveValue("07ABCDE1234F1Z5");
    await page.unroute("**/api/v1/tax-profile");
    await save.click();
    await expect(page.getByRole("status")).toHaveText("Billing and tax profiles saved.");
    await rate.fill("100.00001");
    await rate.blur();
    await expect(page.getByRole("status")).toBeEmpty();
    await expect(page.locator(".error-text")).not.toContainText(/\^|\$|pattern|regex/i);
    await page.getByLabel("GST registered", { exact: true }).uncheck();
    await save.click();
    await expect(page.getByRole("status")).toHaveText("Billing and tax profiles saved.");
  });
}
