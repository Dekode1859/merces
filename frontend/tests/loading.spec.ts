import { test, expect } from "@playwright/test";
import { chooseOption } from "./select";

test.skip(!process.env.MERCES_OIDC_TEST, "Requires the isolated loopback OIDC server");

for (const width of [1440, 390]) {
  test(`workspace theme toggle persists and preserves settings edits at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/#/login");
    await page.getByRole("button", { name: "Continue to sign in", exact: true }).click();
    await page.getByLabel("Test user").selectOption("alice");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await page.getByRole("link", { name: "Settings", exact: true }).click();
    const theme = page.getByRole("combobox", { name: "Theme", exact: true });
    const root = page.locator("html");
    await chooseOption(theme, "Light");
    await page.getByRole("button", { name: "Save settings", exact: true }).click();
    await expect(root).toHaveAttribute("data-mantine-color-scheme", "light");
    await page.getByRole("button", { name: "Switch to dark mode", exact: true }).click();
    await expect(theme).toHaveValue("Dark");
    await expect(root).toHaveAttribute("data-mantine-color-scheme", "dark");
    const timezone = page.getByLabel("Timezone", { exact: true });
    await timezone.fill("Asia/Dubai");
    await page.getByRole("button", { name: "Switch to light mode", exact: true }).click();
    await expect(theme).toHaveValue("Light");
    await expect(timezone).toHaveValue("Asia/Dubai");
    await page.getByRole("link", { name: "Invoices", exact: true }).click();
    await expect(page.getByRole("button", { name: "Switch to dark mode", exact: true })).toBeVisible();
    await page.reload();
    await expect(root).toHaveAttribute("data-mantine-color-scheme", "light");
    await page.route("**/api/v1/settings", async (route) => {
      if (route.request().method() === "PATCH")
        await route.fulfill({ status: 503, json: { code: "UNAVAILABLE", message: "Theme could not be saved." } });
      else await route.continue();
    });
    await page.getByRole("button", { name: "Switch to dark mode", exact: true }).click();
    await expect(page.getByRole("alert")).toContainText("Theme could not be saved.");
    await expect(root).toHaveAttribute("data-mantine-color-scheme", "light");
    await expect(page.getByRole("button", { name: "Switch to dark mode", exact: true })).toBeEnabled();
  });

  test(`sign-in transitions use a centered generic loader at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.emulateMedia({ colorScheme: width === 390 ? "dark" : "light" });
    let releaseSession!: () => void;
    const sessionGate = new Promise<void>((resolve) => { releaseSession = resolve; });
    await page.route("**/api/auth/session", async (route) => {
      await sessionGate;
      await route.continue();
    });
    await page.goto("/#/login");
    const status = page.getByRole("status", { name: "Loading", exact: true });
    await expect(status).toBeVisible();
    await expect(status).toHaveText("");
    const box = await status.boundingBox();
    expect(Math.abs(box!.x + box!.width / 2 - width / 2)).toBeLessThan(2);
    expect(Math.abs(box!.y + box!.height / 2 - 450)).toBeLessThan(2);
    const spinner = page.locator(".loading-screen-spinner");
    expect(await spinner.evaluate((element) => getComputedStyle(element, "::after").animationName)).not.toBe("none");
    await page.emulateMedia({ reducedMotion: "reduce" });
    expect(await spinner.evaluate((element) => getComputedStyle(element, "::after").animationName)).toBe("none");
    releaseSession();
    // Cancel only the first external navigation to inspect the outgoing screen.
    await page.evaluate(() => {
      window.navigation.addEventListener("navigate", (event) => event.preventDefault(), { once: true });
    });
    await page.getByRole("button", { name: "Continue to sign in", exact: true }).click();
    await expect(status).toHaveText("Loading…");
    await expect(page.getByText(/Checking your sign-in|Loading workspace|Opening sign-in/)).toHaveCount(0);
    await page.goto("/api/auth/login");
    await page.getByLabel("Test user").selectOption("alice");
    let releaseAccount!: () => void;
    const accountGate = new Promise<void>((resolve) => { releaseAccount = resolve; });
    await page.route("**/api/v1/me", async (route) => {
      await accountGate;
      await route.continue();
    });
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(status).toHaveText("Loading…");
    releaseAccount();
    await expect(page.getByRole("heading", { name: /^Hello/ })).toBeVisible();
    await expect(status).toHaveCount(0);
  });
}
