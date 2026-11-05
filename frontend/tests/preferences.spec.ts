import { test, expect } from "@playwright/test";
import { chooseOption } from "./select";

test("saved theme follows the account, survives reload, and system mode tracks the device", async ({ page, request }) => {
  await request.patch("/api/v1/settings", { data: { ui_preferences: { theme: "system" } } });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.addInitScript(() => sessionStorage.setItem("merces-session", "active"));
  await page.goto("/#/settings");
  const root = page.locator("html");
  const theme = page.getByRole("combobox", { name: "Theme", exact: true });
  await expect(root).toHaveAttribute("data-mantine-color-scheme", "dark");
  for (const selected of ["Light", "Dark"]) {
    await chooseOption(theme, selected);
    await page.getByRole("button", { name: "Save settings", exact: true }).click();
    await expect(root).toHaveAttribute("data-mantine-color-scheme", selected.toLowerCase());
    await page.reload();
    await expect(theme).toHaveValue(selected);
    await expect(root).toHaveAttribute("data-mantine-color-scheme", selected.toLowerCase());
    expect((await (await request.get("/api/v1/settings")).json()).ui_preferences.theme).toBe(selected.toLowerCase());
  }
  await chooseOption(theme, "System");
  await page.getByRole("button", { name: "Save settings", exact: true }).click();
  await page.emulateMedia({ colorScheme: "light" });
  await expect(root).toHaveAttribute("data-mantine-color-scheme", "light");
  await page.emulateMedia({ colorScheme: "dark" });
  await expect(root).toHaveAttribute("data-mantine-color-scheme", "dark");
  expect(await page.evaluate(() => Object.keys(localStorage))).toEqual([]);
  await page.getByRole("button", { name: "Log out", exact: true }).click();
  await expect(page.getByRole("menuitem", { name: "Log out of all devices", exact: true })).toHaveCount(0);
  await page.getByRole("menuitem", { name: "Log out", exact: true }).click();
  await expect(page).toHaveURL(/\/#\/$/);
});
