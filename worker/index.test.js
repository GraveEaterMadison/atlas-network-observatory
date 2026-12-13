import test from "node:test";
import assert from "node:assert/strict";
import worker from "./index.js";

const env = { DB: {} };

test("health endpoint reports protocol and hosting backend", async () => {
  const response = await worker.fetch(new Request("https://atlas.example/health"), env);
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), {
    status: "ok",
    service: "atlas-community-registry",
    protocol: 1,
    backend: "cloudflare-workers-d1",
    enrollment: "disabled-pending-protocol-parity"
  });
  assert.equal(response.headers.get("cache-control"), "no-store");
});

test("registry endpoints fail closed before signature parity is proven", async () => {
  for (const path of ["/v1/enroll", "/v1/reports", "/v1/invitations", "/v1/revocations"]) {
    const response = await worker.fetch(new Request("https://atlas.example" + path), env);
    assert.equal(response.status, 503, path);
    assert.match((await response.json()).error, /not enabled/i);
  }
});

test("unknown paths return JSON 404", async () => {
  const response = await worker.fetch(new Request("https://atlas.example/nope"), env);
  assert.equal(response.status, 404);
  assert.deepEqual(await response.json(), { error: "not found" });
});
