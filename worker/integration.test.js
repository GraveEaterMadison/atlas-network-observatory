import assert from "node:assert/strict";
import { createHash, generateKeyPairSync, sign } from "node:crypto";
import { spawn, spawnSync } from "node:child_process";

const token = "atlas-local-integration-test-token-".padEnd(48, "x");
const rateSecret = "atlas-local-rate-limit-secret-".padEnd(48, "r");
const base = "http://127.0.0.1:8787";
const apply = spawnSync("npx", ["wrangler", "d1", "migrations", "apply", "atlas-community-registry", "--local", "--force"], { stdio: "inherit" });
assert.equal(apply.status, 0, "D1 local migrations must apply");
const server = spawn("npx", ["wrangler", "dev", "--local", "--ip", "127.0.0.1", "--port", "8787", "--var", "REGISTRY_ENABLED:true", "--var", "ATLAS_ADMIN_TOKEN:" + token, "--var", "RATE_LIMIT_SECRET:" + rateSecret], { stdio: "ignore" });
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
async function waitForServer() {
  for (let i = 0; i < 60; i++) {
    try { const r = await fetch(base + "/health"); if (r.ok) return; } catch {}
    await sleep(500);
  }
  throw new Error("Wrangler dev server did not become ready");
}
async function request(path, body, auth) {
  const headers = { "content-type": "application/json" };
  if (auth) headers.authorization = "Bearer " + auth;
  const response = await fetch(base + path, { method: "POST", headers, body: JSON.stringify(body) });
  return { status: response.status, body: await response.json() };
}
function pair() {
  const kp = generateKeyPairSync("ed25519");
  const pem = kp.publicKey.export({ type: "spki", format: "pem" }).toString();
  const der = kp.publicKey.export({ type: "spki", format: "der" });
  return { ...kp, pem, keyId: createHash("sha256").update(der.subarray(12)).digest("hex") };
}
function sorted(v) {
  if (Array.isArray(v)) return v.map(sorted);
  if (v && typeof v === "object") return Object.fromEntries(Object.keys(v).sort().map(k => [k, sorted(v[k])]));
  return v;
}
const canonical = v => Buffer.from(JSON.stringify(sorted(v)));
const stamp = (ms) => new Date(ms).toISOString().replace(".000Z", "Z");
function signedReport(nodeId, kp, extra = 0) {
  const now = Date.now();
  const payload = {
    protocol_version: 2, node_id: nodeId,
    issued_at: stamp(now - 60_000), expires_at: stamp(now + 600_000),
    measurements: [{ kind: "ping", target_id: "integration-target", values: { rtt_ms: 10 + extra, success: true, sample_count: 2 } }]
  };
  return { ...payload, key_id: kp.keyId, signature: sign(null, canonical(payload), kp.privateKey).toString("base64") };
}
try {
  await waitForServer();
  const health = await fetch(base + "/health").then(r => r.json());
  assert.equal(health.registry_enabled, true);

  const noAuth = await request("/v1/invitations", { ttl_seconds: 300 });
  assert.equal(noAuth.status, 401);

  const invite = await request("/v1/invitations", { ttl_seconds: 300 }, token);
  assert.equal(invite.status, 201);
  const first = pair();
  const enrollment = await request("/v1/enroll", { invitation_token: invite.body.invitation_token, public_key_pem: first.pem });
  assert.equal(enrollment.status, 201);
  const nodeId = enrollment.body.node_id;
  assert.match(nodeId, /^[a-f0-9]{32}$/);

  const report = signedReport(nodeId, first);
  const accepted = await request("/v1/reports", { report });
  assert.equal(accepted.status, 201);
  assert.equal((await request("/v1/reports", { report })).status, 400, "duplicate report must be rejected");

  const summary = await fetch(base + "/v1/registry").then(r => r.json());
  assert.equal(summary.active_nodes, 1);
  assert.equal(summary.report_count, 1);
  const feed = await fetch(base + "/v1/reports?limit=10").then(r => r.json());
  assert.equal(feed.reports.length, 1);
  assert.equal(feed.reports[0].node_id, nodeId);

  const second = pair();
  const now = stamp(Date.now());
  const rotationBody = { protocol_version: 2, node_id: nodeId, old_key_id: first.keyId, new_key_id: second.keyId, issued_at: now };
  const statement = { ...rotationBody, signature: sign(null, canonical(rotationBody), first.privateKey).toString("base64") };
  const rotated = await request("/v1/nodes/" + nodeId + "/rotate", { statement, new_public_key_pem: second.pem });
  assert.equal(rotated.status, 200);
  assert.equal((await request("/v1/reports", { report: signedReport(nodeId, first, 1) })).status, 400);
  assert.equal((await request("/v1/reports", { report: signedReport(nodeId, second, 2) })).status, 201);

  const revoked = await request("/v1/nodes/" + nodeId + "/revoke", { reason_code: "operator_request" }, token);
  assert.equal(revoked.status, 200);
  const revocations = await fetch(base + "/v1/revocations").then(r => r.json());
  assert.equal(revocations.revoked_nodes[0].node_id, nodeId);
  assert.equal((await request("/v1/reports", { report: signedReport(nodeId, second, 3) })).status, 400);

  const deleted = await request("/v1/nodes/" + nodeId + "/delete", {}, token);
  assert.equal(deleted.status, 200);
  assert.equal(deleted.body.deleted_reports, 2);
  const afterDelete = await fetch(base + "/v1/registry").then(r => r.json());
  assert.equal(afterDelete.report_count, 0);

  const reused = await request("/v1/enroll", { invitation_token: invite.body.invitation_token, public_key_pem: pair().pem });
  assert.equal(reused.status, 400, "invitation must be single-use");
  console.log("ATLAS Worker D1 integration passed: invite, enroll, sign, store, deduplicate, feed, rotate, revoke and delete.");
} finally {
  server.kill("SIGTERM");
}
