import { test, expect } from "@playwright/test";
import { PrivateCache } from "../src/private-cache";

test("private cache deduplicates reads, expires and invalidates after writes", async () => {
  let now = 0, calls = 0;
  const cache = new PrivateCache(() => now);
  cache.bind("A");
  const read = () => cache.load("/clients?page=1", async () => ++calls);
  expect(await Promise.all([read(), read()])).toEqual([1, 1]);
  expect(await read()).toBe(1);
  cache.invalidate();
  expect(await read()).toBe(2);
  now = 60_000;
  expect(await read()).toBe(3);
  expect(await cache.load("/clients?page=2", async () => ++calls)).toBe(4);
});

test("switching accounts and logout clear data and reject previous in-flight responses", async () => {
  const cache = new PrivateCache();
  cache.bind("A");
  await cache.load("/issuer-profile", async () => "A private profile");
  let resolve!: (value: string) => void;
  const pending = cache.load("/invoices", () => new Promise<string>((done) => { resolve = done; }));
  cache.bind("B");
  resolve("A private invoices");
  await expect(pending).rejects.toThrow("Account session changed");
  expect(await cache.load("/issuer-profile", async () => "B private profile")).toBe("B private profile");
  cache.reset();
  cache.bind("A");
  expect(await cache.load("/issuer-profile", async () => "A fresh profile")).toBe("A fresh profile");
});

test("failed responses are not cached", async () => {
  const cache = new PrivateCache();
  cache.bind("A");
  await expect(cache.load("/settings", async () => { throw new Error("offline"); })).rejects.toThrow("offline");
  expect(await cache.load("/settings", async () => "saved settings")).toBe("saved settings");
});

test("an old session's authorization failure cannot log out a new account", async ({ page }) => {
  let principal = "A";
  let release!: () => void;
  const delayed = new Promise<void>((done) => { release = done; });
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.searchParams.get("search") === "old-session") {
      await delayed;
      await route.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ code: "UNAUTHENTICATED", message: "Expired" }) });
      return;
    }
    const body = url.pathname.endsWith("/me")
      ? { id: principal === "A" ? "11111111-1111-4111-8111-111111111111" : "22222222-2222-4222-8222-222222222222", display_name: `User ${principal}` }
      : url.pathname.endsWith("/settings")
        ? { locale: "en-IN", timezone: "Asia/Kolkata", date_format: "DD/MM/YYYY" }
        : url.pathname.endsWith("/clients/summary")
          ? { total_clients: 0, active_clients: 0, archived_clients: 0, served_clients: 0 }
          : url.pathname.endsWith("/summary")
            ? { invoice_count: 0, clients_served: 0, services_billed: 0, billed_amount: "0.00", paid_amount: "0.00", unpaid_amount: "0.00" }
            : { items: [], total: 0, page: 1, page_size: 25 };
    await route.fulfill({ contentType: "application/json", body: JSON.stringify(body) });
  });
  const login = async () => {
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await page.getByRole("button", { name: "Continue to workspace" }).click();
    await expect(page.getByRole("heading", { name: `Hello, User ${principal}.` })).toBeVisible();
  };
  await page.goto("/#/login");
  await login();
  await page.getByRole("link", { name: "Clients", exact: true }).click();
  const requested = page.waitForRequest((r) => new URL(r.url()).searchParams.get("search") === "old-session");
  await page.getByLabel("Search clients", { exact: true }).fill("old-session");
  await requested;
  await page.getByRole("button", { name: "Log out" }).click();
  await page.getByRole("menuitem", { name: "Log out", exact: true }).click();
  principal = "B";
  // Keep this document and its old request alive while entering the login route.
  await page.evaluate(() => { location.hash = "/login"; });
  await login();
  const response = page.waitForResponse((r) => new URL(r.url()).searchParams.get("search") === "old-session");
  release();
  await (await response).finished();
  await page.evaluate(() => new Promise<void>((done) => requestAnimationFrame(() => requestAnimationFrame(() => done()))));
  await expect(page.getByRole("heading", { name: "Hello, User B." })).toBeVisible();
});
