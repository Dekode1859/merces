// Keep browser cookies and CSRF requests on the Pages origin; credentials stay
// in FastAPI. API_ORIGIN is the HTTPS Coolify origin for this Pages environment.
export async function onRequest({ request, env }) {
  let target;
  try {
    target = new URL(env.API_ORIGIN);
    if (
      target.protocol !== "https:" || target.username || target.password ||
      target.pathname !== "/" || target.search || target.hash
    ) throw new Error("Invalid API origin");
  } catch {
    return failure(503, "API_NOT_CONFIGURED", "The API origin is not configured.");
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
