import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createHash, generateKeyPairSync, sign } from "node:crypto";
import worker, { canonical, fingerprint, verify, validate } from "./index.js";
import { clientRateSubject, enforceRequestRateLimits } from "./rate-limit.js";

const disabledEnv = { DB: {}, REGISTRY_ENABLED: "false" };

test("health endpoint reports registry remains disabled until launch approval", async () => {
  const response = await worker.fetch(new Request("https://atlas.example/health"), disabledEnv);
  assert.equal(response.status, 200);
  const body = await response.json();
  assert.equal(body.status, "ok");
  assert.equal(body.backend, "cloudflare-workers-d1");
  assert.equal(body.registry_enabled, false);
});

test("admin database health rejects missing or incorrect bearer tokens", async () => {
  const env = { DB: { prepare() { throw new Error("database must not be queried before auth"); } }, ATLAS_ADMIN_TOKEN: "a".repeat(48), REGISTRY_ENABLED: "false" };
  for (const authorization of [undefined, "Bearer " + "b".repeat(48)]) {
    const headers = authorization ? { authorization } : {};
    const response = await worker.fetch(new Request("https://atlas.example/admin/health", { headers }), env);
    assert.equal(response.status, 401);
  }
});

test("admin database health reports required D1 tables without enabling registry", async () => {
  const expected = ["enrollment_invitations", "lifecycle_events", "nodes", "rate_windows", "reports"];
  const env = {
    ATLAS_ADMIN_TOKEN: "a".repeat(48),
    REGISTRY_ENABLED: "false",
    DB: {
      prepare(sql) {
        if (sql.includes("INSERT INTO rate_windows")) return { bind() { return this; }, async first() { return { hits: 1 }; } };
        if (sql.includes("DELETE FROM rate_windows")) return { bind() { return this; }, async run() { return { success: true }; } };
        assert.match(sql, /sqlite_master/);
        return { bind(...args) { assert.deepEqual(args, expected); return this; }, async all() { return { results: expected.map(name => ({ name })) }; } };
      }
    }
  };
  const response = await worker.fetch(new Request("https://atlas.example/admin/health", { headers: { authorization: "Bearer " + env.ATLAS_ADMIN_TOKEN } }), env);
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), { status: "ok", database: "connected", schema_ready: true, tables: expected, missing: [] });
  assert.equal(env.REGISTRY_ENABLED, "false");
});

test("all registry routes fail closed while launch flag is off", async () => {
  for (const path of ["/v1/enroll", "/v1/reports", "/v1/invitations", "/v1/revocations", "/v1/registry"]) {
    const response = await worker.fetch(new Request("https://atlas.example" + path), disabledEnv);
    assert.equal(response.status, 503, path);
  }
});

test("RFC 8785 canonical bytes match ECMAScript and Python fixture semantics", () => {
  const value = { z: 10.0, a: "café", nested: { y: 1e-7, x: 1e+21 }, arr: [true, null, -0] };
  assert.equal(new TextDecoder().decode(canonical(value)), '{"a":"café","arr":[true,null,0],"nested":{"x":1e+21,"y":1e-7},"z":10}');
});

test("Worker verifies an Ed25519 signature over canonical protocol bytes", async () => {
  const { privateKey, publicKey } = generateKeyPairSync("ed25519");
  const pem = publicKey.export({ type: "spki", format: "pem" }).toString();
  const now = new Date();
  const issued = new Date(now.getTime() - 60_000).toISOString().replace(".000Z", "Z");
  const expires = new Date(now.getTime() + 600_000).toISOString().replace(".000Z", "Z");
  const payload = {
    protocol_version: 2,
    node_id: "node-test-001",
    issued_at: issued,
    expires_at: expires,
    measurements: [{ kind: "ping", target_id: "target-1", values: { rtt_ms: 10.0, success: true } }]
  };
  validate(payload);
  const signature = sign(null, Buffer.from(canonical(payload)), privateKey).toString("base64");
  const rawPublic = publicKey.export({ type: "spki", format: "der" }).subarray(12);
  assert.equal(await fingerprint(pem), createHash("sha256").update(rawPublic).digest("hex"));
  assert.equal(await verify(pem, canonical(payload), Buffer.from(signature, "base64")), true);
  const tampered = { ...payload, measurements: [{ ...payload.measurements[0], values: { rtt_ms: 11, success: true } }] };
  assert.equal(await verify(pem, canonical(tampered), Buffer.from(signature, "base64")), false);
});

test("invalid measurement fields and unsafe numeric values are rejected", () => {
  const payload = {
    protocol_version: 2, node_id: "node-test-001",
    issued_at: "2026-12-13T00:00:00Z", expires_at: "2026-12-13T00:10:00Z",
    measurements: [{ kind: "ping", target_id: "target-1", values: { rtt_ms: Number.MAX_SAFE_INTEGER + 1 } }]
  };
  assert.throws(() => validate(payload), /safe numbers/);
});

test("public API responses allow only the published GitHub Pages origin", async () => {
  const response = await worker.fetch(new Request("https://atlas.example/health"), disabledEnv);
  assert.equal(response.headers.get("access-control-allow-origin"), "https://graveeatermadison.github.io");
  const preflight = await worker.fetch(new Request("https://atlas.example/v1/registry", { method: "OPTIONS" }), disabledEnv);
  assert.equal(preflight.status, 204);
  assert.equal(preflight.headers.get("access-control-allow-methods"), "GET, POST, OPTIONS");
});

test("unknown paths return JSON 404", async () => {
  const response = await worker.fetch(new Request("https://atlas.example/nope"), disabledEnv);
  assert.equal(response.status, 404);
  assert.deepEqual(await response.json(), { error: "not found" });
});

test("browser app falls back to the full snapshot before compact views exist", () => {
  const app = readFileSync(new URL("../web/app.js", import.meta.url), "utf8");
  assert.ok(app.includes('loadJson("data/summary.json").catch(() => loadJson("data/observatory.json"))'));
});

test("client rate-limit subjects are isolated and do not contain raw addresses", async () => {
  const firstAddress = "203.0.113.10";
  const secondAddress = "203.0.113.11";
  const secret = "test-rate-limit-secret-with-at-least-32-characters";
  const first = await clientRateSubject(new Request("https://atlas.example/v1/reports", {
    headers: { "CF-Connecting-IP": firstAddress },
  }), secret);
  const second = await clientRateSubject(new Request("https://atlas.example/v1/reports", {
    headers: { "CF-Connecting-IP": secondAddress },
  }), secret);
  assert.match(first, /^client:[a-f0-9]{32}$/);
  assert.notEqual(first, second);
  assert.ok(!first.includes(firstAddress));
  assert.equal(await clientRateSubject(new Request("https://atlas.example/"), secret), "client:unknown");
  await assert.rejects(
    () => clientRateSubject(new Request("https://atlas.example/"), "short"),
    /RATE_LIMIT_SECRET/,
  );
  assert.notEqual(
    await clientRateSubject(new Request("https://atlas.example/", {
      headers: { "CF-Connecting-IP": firstAddress },
    }), secret),
    await clientRateSubject(new Request("https://atlas.example/", {
      headers: { "CF-Connecting-IP": firstAddress },
    }), secret + "-rotated"),
  );
});

test("request limits charge the client bucket before the global ceiling", async () => {
  const subjects = [];
  const db = {
    prepare() {
      return {
        bind(...args) {
          return {
            first: async () => { subjects.push(args[0]); return { hits: 1 }; },
            run: async () => {},
          };
        },
      };
    },
  };
  await enforceRequestRateLimits(db, new Request("https://atlas.example/v1/reports", {
    headers: { "CF-Connecting-IP": "198.51.100.8" },
  }), "test-rate-limit-secret-with-at-least-32-characters");
  assert.equal(subjects.length, 2);
  assert.match(subjects[0], /^client:[a-f0-9]{32}$/);
  assert.equal(subjects[1], "global");
});

test("Worker entrypoint remains formatted as readable source", () => {
  const source = readFileSync(new URL("./index.js", import.meta.url), "utf8");
  const lines = source.split("\n");
  assert.ok(lines.length > 100);
  assert.ok(Math.max(...lines.map((line) => line.length)) < 300);
});

test("browser modules exist and the page loads the app as a module", async () => {
  const page = readFileSync(new URL("../web/index.html", import.meta.url), "utf8");
  assert.ok(page.includes('<script type="module" src="app.js">'));
  const app = readFileSync(new URL("../web/app.js", import.meta.url), "utf8");
  for (const [, file] of app.matchAll(/from "\.\/([\w-]+\.js)"/g)) await import(new URL("../web/" + file, import.meta.url));
});