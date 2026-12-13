const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", "x-content-type-options": "nosniff", "referrer-policy": "no-referrer" } });

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/health") {
      return json({ status: "ok", service: "atlas-community-registry", protocol: 1, backend: "cloudflare-workers-d1", enrollment: "disabled-pending-protocol-parity" });
    }
    // Fail closed until the Python and Worker canonical-signature implementations
    // have cross-language fixtures proving byte-for-byte Ed25519 compatibility.
    if (url.pathname.startsWith("/v1/")) {
      return json({ error: "registry endpoints are not enabled until protocol parity tests pass" }, 503);
    }
    return json({ error: "not found" }, 404);
  }
};
