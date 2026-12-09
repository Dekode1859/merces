import { privateCache } from "./private-cache";

export const OIDC_MODE = import.meta.env.VITE_AUTH_MODE === "oidc";
export const LOCAL_MODE = import.meta.env.VITE_AUTH_MODE === "local";
const base = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");
let csrf: string | null = null;
let expiry: ReturnType<typeof setTimeout> | undefined;
const channel = OIDC_MODE && typeof BroadcastChannel !== "undefined"
  ? new BroadcastChannel("merces-session") : null;
if (channel) channel.onmessage = () => endSession("other-tab");

export function resetSession() {
  csrf = null;
  clearTimeout(expiry);
}

function endSession(reason: "expired" | "other-tab" | "forbidden") {
  resetSession();
  privateCache.reset();
  window.dispatchEvent(new CustomEvent("merces-session-ended", { detail: reason }));
}

export async function sessionInfo(): Promise<{ authenticated: boolean; account_id?: string; expires_at?: string }> {
  const version = privateCache.sessionVersion;
  const response = await fetch(`${base}/api/auth/session`, {
    credentials: "include", cache: "no-store", signal: AbortSignal.timeout(15000),
  });
  if (!response.ok) throw new Error("Cannot check your sign-in session. Please try again.");
  const value = await response.json();
  if (version !== privateCache.sessionVersion) throw new Error("Account session changed.");
  resetSession();
  if (value.authenticated) {
    if (typeof value.csrf_token !== "string" || typeof value.account_id !== "string" || !Number.isFinite(Date.parse(value.expires_at)))
      throw new Error("The sign-in service returned an invalid session.");
    csrf = value.csrf_token;
    expiry = setTimeout(() => endSession("expired"), Math.max(0, Date.parse(value.expires_at) - Date.now()));
  }
  return value;
}

export async function sessionFetch(url: string, init: RequestInit = {}) {
  const version = privateCache.sessionVersion;
  const method = init.method ?? "GET";
  const headers = new Headers(init.headers);
  if (OIDC_MODE && !["GET", "HEAD", "OPTIONS"].includes(method)) {
    if (!csrf) await sessionInfo();
    if (!csrf) {
      endSession("expired");
      throw new Error("Sign in before trying again.");
    }
    headers.set("X-CSRF-Token", csrf);
  }
  if (version !== privateCache.sessionVersion) throw new Error("Account session changed.");
  const response = await fetch(url, { ...init, headers, credentials: "include" });
  if (!LOCAL_MODE && version === privateCache.sessionVersion) {
    if (response.status === 401) endSession("expired");
    if (response.status === 403) endSession("forbidden");
  }
  if (OIDC_MODE && (response.status !== 401 && response.status !== 403)
    && version !== privateCache.sessionVersion) throw new Error("Account session changed.");
  return response;
}

export function startLogin() {
  channel?.postMessage("changed");
  resetSession();
  privateCache.reset();
  location.assign(`${base}/api/auth/login`);
}

export async function signOut(all = false) {
  const response = await sessionFetch(`${base}/api/auth/logout${all ? "-all" : ""}`, {
    method: "POST", signal: AbortSignal.timeout(15000),
  });
  if (!response.ok) throw new Error("Sign-out could not be completed. Please try again.");
  channel?.postMessage("changed");
  resetSession();
}
