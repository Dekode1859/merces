// Server-only token resolution shared by the Vite integration and its tests.
export function developmentToken(
  target: string,
  serviceKey: string,
  request: typeof fetch = fetch,
  clock: () => number = Date.now,
) {
  let session: { access_token: string; expires_at: number } | undefined;
  let resolving: Promise<void> | undefined;
  return async function token(): Promise<string> {
    if (!session || session.expires_at * 1000 < clock() + 30000) {
      resolving ??= (async () => {
        const response = await request(
          `${target}/internal/development/session`,
          {
            method: "POST",
            headers: { Authorization: `Bearer ${serviceKey}` },
            signal: AbortSignal.timeout(5000),
          },
        );
        if (!response.ok)
          throw new Error("Authentication service is unavailable.");
        const data: unknown = await response.json();
        if (
          !data ||
          typeof data !== "object" ||
          !("access_token" in data) ||
          typeof data.access_token !== "string" ||
          !("expires_at" in data) ||
          typeof data.expires_at !== "number" ||
          data.expires_at * 1000 <= clock()
        ) {
          throw new Error(
            "Authentication service returned an invalid session.",
          );
        }
        session = {
          access_token: data.access_token,
          expires_at: data.expires_at,
        };
      })().finally(() => {
        resolving = undefined;
      });
      await resolving;
    }
    return session!.access_token;
  };
}
