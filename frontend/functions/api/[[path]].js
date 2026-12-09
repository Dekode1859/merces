// The browser uses its own /api path so OIDC cookies remain on the Pages origin.
// APP_MODE is the same Pages variable used by the build and the Function runtime.
const upstreamBindings = {
  staging: "STAGING_API_ORIGIN",
  production: "PRODUCTION_API_ORIGIN",
};

export async function onRequest({ request, env }) {
  if (!Object.hasOwn(upstreamBindings, env.APP_MODE)) {
    return failure(503, "API_NOT_CONFIGURED", "APP_MODE must be staging or production.");
  }
  const binding = upstreamBindings[env.APP_MODE];
  const target = URL.parse(env[binding]);
  if (!target || target.protocol !== "https:" || target.pathname !== "/" || target.search || target.hash || target.username || target.password) {
    return failure(503, "API_NOT_CONFIGURED", `${binding} must be an HTTPS origin.`);
  }

  const incoming = new URL(request.url);
  if (target.origin === incoming.origin) {
    return failure(503, "API_NOT_CONFIGURED", "The API origin must be separate from Pages.");
  }
  target.pathname = incoming.pathname;
  target.search = incoming.search;
  const headers = new Headers(request.headers);
  headers.delete("host");
  try {
    const upstream = await fetch(new Request(target, request), {
      headers, redirect: "manual", cache: "no-store",
    });
    const response = new Response(upstream.body, upstream);
    response.headers.set("Cache-Control", "no-store");
    return response;
  } catch {
    console.error("API upstream request failed");
    return failure(502, "API_UNAVAILABLE", "The API is unavailable. Please try again.");
  }
}

function failure(status, code, message) {
  return Response.json({ code, message }, {
    status, headers: { "Cache-Control": "no-store" },
  });
}
