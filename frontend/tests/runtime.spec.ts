import { test, expect } from "@playwright/test";
import { spawnSync } from "node:child_process";
import { resolve } from "node:path";

for (const scenario of [
  { name: "missing mode", env: {}, message: "APP_MODE must be explicitly set" },
  {
    name: "staging with development settings",
    env: { APP_MODE: "staging", DEV_ACCOUNT_ID: "unused" },
    message: "Staging refuses DEV_*",
  },
  {
    name: "staging with development authentication",
    env: { APP_MODE: "staging", AUTH_MODE: "development" },
    message: "Deployed builds require OIDC",
  },
  {
    name: "production with development settings",
    env: { APP_MODE: "production", DEV_DATABASE_PATH: "unused.sqlite3" },
    message: "Production refuses DEV_*",
  },
  {
    name: "development production build",
    env: { APP_MODE: "development" },
    message: "Deployed builds require APP_MODE=staging or production",
  },
]) {
  test(`build refuses ${scenario.name}`, () => {
    const env = Object.fromEntries(
      Object.entries(process.env).filter(
        ([key]) => !["APP_MODE", "AUTH_MODE"].includes(key) && !key.startsWith("DEV_"),
      ),
    );
    const root = resolve(import.meta.dirname, "..");
    const result = spawnSync(
      process.execPath,
      [resolve(root, "node_modules/vite/bin/vite.js"), "build"],
      {
        cwd: root,
        env: { ...env, ...scenario.env },
        encoding: "utf8",
        timeout: 15000,
      },
    );
    expect(result.status).not.toBe(0);
    expect(result.stderr + result.stdout).toContain(scenario.message);
  });
}
