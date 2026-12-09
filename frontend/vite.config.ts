import { developmentToken } from "./development-auth.ts";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ command, mode }) => {
  const env = { ...loadEnv(mode, process.cwd(), ""), ...process.env };
  const development = env.APP_MODE === "development";
  const local = env.APP_MODE === "local";
  const authMode = env.AUTH_MODE ?? (local ? "local" : development && env.DEV_ACCOUNT_ID ? "development" : "oidc");
  const databaseBackend = env.DATABASE_BACKEND ?? (env.SUPABASE_URL ? "supabase-rest" : "sqlite");
  const localIdentity = development && authMode === "development";
  if (!["local", "development", "staging", "production"].includes(env.APP_MODE ?? "")) {
    throw new Error(
      "APP_MODE must be explicitly set to local, development, staging or production.",
    );
  }
  if (
    !development && !local &&
    Object.entries(env).some(([key, value]) => key.startsWith("DEV_") && value)
  ) {
    throw new Error(`${env.APP_MODE === "staging" ? "Staging" : "Production"} refuses DEV_* configuration.`);
  }
  if (!development && !local && authMode !== "oidc") {
    throw new Error("Deployed builds require OIDC authentication.");
  }
  if (local && (authMode !== "local" || databaseBackend !== "sqlite" || env.VITE_API_BASE_URL)) {
    throw new Error("Local mode requires SQLite, local identity and same-origin API requests.");
  }
  if (command === "build" && development) {
    throw new Error("Deployed builds require APP_MODE=staging or production.");
  }
  if (
    localIdentity &&
    [
      ...(databaseBackend === "supabase-rest" ? [] : ["DEV_DATABASE_PATH"]),
      "DEV_ACCOUNT_ID",
      "DEV_AUTH_SIGNING_KEY",
    ].some((key) => !env[key])
  ) {
    throw new Error(
      "Development requires configured storage, DEV_ACCOUNT_ID and DEV_AUTH_SIGNING_KEY.",
    );
  }
  const target = env.MERCES_API_TARGET || "http://127.0.0.1:8000";
  if (
    (development || local) &&
    !["127.0.0.1", "localhost", "[::1]"].includes(new URL(target).hostname)
  ) {
    throw new Error(
      "The local workspace must use a loopback API origin.",
    );
  }
  const token = developmentToken(target, env.DEV_AUTH_SIGNING_KEY || "");
  return {
    plugins: [
      react(),
      ...(localIdentity
        ? [
            {
              name: "local-authentication",
              configureServer(server: import("vite").ViteDevServer) {
                server.middlewares.use(async (request, response, next) => {
                  if (!request.url?.startsWith("/api/")) return next();
                  if (
                    (request.headers.origin &&
                      request.headers.origin !==
                        `http://${request.headers.host}`) ||
                    request.headers["sec-fetch-site"] === "cross-site"
                  ) {
                    response.writeHead(403, {
                      "Content-Type": "application/json",
                    });
                    response.end(
                      JSON.stringify({
                        code: "FORBIDDEN",
                        message: "Request origin is not allowed.",
                      }),
                    );
                    return;
                  }
                  if (request.headers.authorization) return next();
                  try {
                    request.headers.authorization = `Bearer ${await token()}`;
                    next();
                  } catch {
                    response.writeHead(503, {
                      "Content-Type": "application/json",
                    });
                    response.end(
                      JSON.stringify({
                        code: "AUTH_UNAVAILABLE",
                        message:
                          "Authentication service is unavailable. Please try again.",
                      }),
                    );
                  }
                });
              },
            },
          ]
        : []),
    ],
    define: {
      "import.meta.env.VITE_APP_MODE": JSON.stringify(env.APP_MODE),
      "import.meta.env.VITE_AUTH_MODE": JSON.stringify(local ? "local" : localIdentity ? "development" : "oidc"),
    },
    server: { host: "127.0.0.1", proxy: { "/api": { target } } },
  };
});
