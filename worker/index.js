import {
  RateLimitError,
  enforceRequestRateLimits,
  rate,
} from "./rate-limit.js";

const MAX_BODY = 65536,
  CLOCK_SKEW = 300,
  REPORT_LIFETIME = 3600,
  ROTATION_WINDOW = 600;
const OPAQUE = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$/,
  NODE = /^[a-f0-9]{32}$/;
const FIELDS = {
  ping: new Set(["rtt_ms", "loss_pct", "success", "sample_count"]),
  dns: new Set(["answer_count", "success", "sample_count"]),
  tls: new Set(["success", "handshake_ms", "tls_version", "sample_count"]),
  http: new Set(["success", "status_code", "latency_ms", "sample_count"]),
};
const COUNTS = new Set(["sample_count", "answer_count", "status_code"]),
  enc = new TextEncoder();
class RegistryError extends Error {}
const reply = (v, s = 200) =>
  new Response(JSON.stringify(v), {
    status: s,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
      "referrer-policy": "no-referrer",
      "access-control-allow-origin": "https://graveeatermadison.github.io",
      vary: "Origin",
    },
  });
const err = (m, s = 400) => reply({ error: m }, s),
  hex = (b) =>
    [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, "0")).join("");
const sorted = (v) =>
  Array.isArray(v)
    ? v.map(sorted)
    : v && typeof v === "object"
      ? Object.fromEntries(
          Object.keys(v)
            .sort()
            .map((k) => [k, sorted(v[k])]),
        )
      : v;
const canonical = (v) => enc.encode(JSON.stringify(sorted(v))); // RFC 8785-compatible after Python rfc8785 migration
function pemDer(p) {
  if (typeof p !== "string" || p.length > 4096)
    throw new RegistryError("invalid Ed25519 public key");
  const m = p.match(
    /^-----BEGIN PUBLIC KEY-----\s+([A-Za-z0-9+/=\s]+)-----END PUBLIC KEY-----\s*$/,
  );
  if (!m) throw new RegistryError("invalid Ed25519 public key");
  let d;
  try {
    d = Uint8Array.from(atob(m[1].replace(/\s/g, "")), (c) => c.charCodeAt(0));
  } catch {
    throw new RegistryError("invalid Ed25519 public key");
  }
  const pre = [48, 42, 48, 5, 6, 3, 43, 101, 112, 3, 33, 0];
  if (d.length !== 44 || pre.some((x, i) => d[i] !== x))
    throw new RegistryError("only Ed25519 public keys are accepted");
  return d;
}
async function fingerprint(p) {
  return hex(await crypto.subtle.digest("SHA-256", pemDer(p).slice(12)));
}
function b64(s) {
  if (
    typeof s !== "string" ||
    s.length > 256 ||
    !/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(s)
  )
    throw new RegistryError("invalid base64 signature");
  try {
    return Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
  } catch {
    throw new RegistryError("invalid base64 signature");
  }
}
async function verify(p, msg, sig) {
  const k = await crypto.subtle.importKey(
    "spki",
    pemDer(p),
    { name: "Ed25519" },
    false,
    ["verify"],
  );
  return crypto.subtle.verify({ name: "Ed25519" }, k, sig, msg);
}
function time(v, n) {
  if (
    typeof v !== "string" ||
    !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)$/.test(v)
  )
    throw new RegistryError(n + " must be an ISO-8601 timestamp with timezone");
  const t = Date.parse(v);
  if (!Number.isFinite(t))
    throw new RegistryError("invalid ISO-8601 timestamp");
  return t / 1000;
}
function validate(p) {
  const keys = [
    "protocol_version",
    "node_id",
    "issued_at",
    "expires_at",
    "measurements",
  ].sort();
  if (
    !p ||
    typeof p !== "object" ||
    Array.isArray(p) ||
    Object.keys(p).sort().join("|") !== keys.join("|")
  )
    throw new RegistryError("unexpected or missing report fields");
  if (p.protocol_version !== 2)
    throw new RegistryError("unsupported protocol version");
  if (
    typeof p.node_id !== "string" ||
    p.node_id.length > 64 ||
    !OPAQUE.test(p.node_id)
  )
    throw new RegistryError("invalid node identifier");
  const issued = time(p.issued_at, "issued_at"),
    expires = time(p.expires_at, "expires_at");
  if (expires <= issued || expires - issued > REPORT_LIFETIME)
    throw new RegistryError(
      "report expiry must be after issue time and within one hour",
    );
  if (!Array.isArray(p.measurements) || p.measurements.length > 100)
    throw new RegistryError(
      "measurements must be a list of at most 100 entries",
    );
  for (const x of p.measurements) {
    if (
      !x ||
      typeof x !== "object" ||
      Array.isArray(x) ||
      Object.keys(x).sort().join("|") !== "kind|target_id|values"
    )
      throw new RegistryError(
        "measurement contains unsupported or missing fields",
      );
    if (typeof x.kind !== "string" || !FIELDS[x.kind])
      throw new RegistryError("unsupported measurement kind");
    if (typeof x.target_id !== "string" || !OPAQUE.test(x.target_id))
      throw new RegistryError("invalid target identifier");
    const v = x.values;
    if (
      !v ||
      typeof v !== "object" ||
      Array.isArray(v) ||
      !Object.keys(v).length ||
      Object.keys(v).some((k) => !FIELDS[x.kind].has(k))
    )
      throw new RegistryError("measurement values contain unsupported fields");
    for (const [k, a] of Object.entries(v)) {
      if (k === "success") {
        if (typeof a !== "boolean")
          throw new RegistryError("success must be boolean");
        continue;
      }
      if (k === "tls_version") {
        if (typeof a !== "string" || !/^TLSv1\.[23]$/.test(a))
          throw new RegistryError("invalid TLS version");
        continue;
      }
      if (
        typeof a !== "number" ||
        !Number.isFinite(a) ||
        a < 0 ||
        Math.abs(a) > Number.MAX_SAFE_INTEGER
      )
        throw new RegistryError(
          "measurement values must be finite, non-negative safe numbers",
        );
      if (COUNTS.has(k) && !Number.isInteger(a))
        throw new RegistryError("count and status fields must be integers");
      if (k === "loss_pct" && a > 100)
        throw new RegistryError("loss_pct must be between 0 and 100");
      if (k === "status_code" && (!Number.isInteger(a) || a < 100 || a > 599))
        throw new RegistryError("invalid HTTP status code");
    }
  }
  return { issued, expires };
}
async function body(req) {
  const l = req.headers.get("content-length");
  if (!l)
    throw Object.assign(new Error("content length required"), { status: 411 });
  if (!/^\d+$/.test(l) || Number(l) > MAX_BODY)
    throw Object.assign(
      new Error("request too large or invalid content length"),
      { status: 413 },
    );
  if (
    (req.headers.get("content-type") || "")
      .split(";")[0]
      .trim()
      .toLowerCase() !== "application/json"
  )
    throw Object.assign(new Error("application/json required"), {
      status: 415,
    });
  const b = new Uint8Array(await req.arrayBuffer());
  if (b.length !== Number(l) || b.length > MAX_BODY)
    throw Object.assign(new Error("request body length mismatch"), {
      status: 400,
    });
  const raw = new TextDecoder("utf-8", { fatal: true }).decode(b);
  let v;
  try {
    v = JSON.parse(raw);
  } catch {
    throw Object.assign(new Error("invalid JSON"), { status: 400 });
  }
  if (!v || typeof v !== "object" || Array.isArray(v))
    throw Object.assign(new Error("JSON object required"), { status: 400 });
  Object.defineProperty(v, "__raw", { value: raw });
  return v;
}
async function isAdmin(req, env) {
  const h = req.headers.get("authorization") || "",
    t = h.startsWith("Bearer ") ? h.slice(7) : "",
    e = env.ATLAS_ADMIN_TOKEN || "";
  if (e.length < 32 || t.length !== e.length) return false;
  const [a, b] = await Promise.all([
    crypto.subtle.digest("SHA-256", enc.encode(t)),
    crypto.subtle.digest("SHA-256", enc.encode(e)),
  ]);
  const x = new Uint8Array(a),
    y = new Uint8Array(b);
  let d = 0;
  for (let i = 0; i < x.length; i++) d |= x[i] ^ y[i];
  return d === 0;
}

async function event(db, id, type, details = {}) {
  await db
    .prepare(
      "INSERT INTO lifecycle_events(node_id,event_type,occurred_at,details_json) VALUES(?,?,?,?)",
    )
    .bind(id, type, Math.floor(Date.now() / 1000), JSON.stringify(details))
    .run();
}
async function makeInvitation(db, d, raw) {
  strictIntegerLexemes(raw);
  const ttl = d.ttl_seconds ?? 3600;
  if (!Number.isInteger(ttl) || ttl < 60 || ttl > 604800)
    throw new RegistryError(
      "invitation lifetime must be between 60 seconds and 7 days",
    );
  const token = hex(crypto.getRandomValues(new Uint8Array(32))),
    digest = hex(await crypto.subtle.digest("SHA-256", enc.encode(token))),
    now = Math.floor(Date.now() / 1000);
  await db
    .prepare(
      "INSERT INTO enrollment_invitations(token_digest,created_at,expires_at) VALUES(?,?,?)",
    )
    .bind(digest, now, now + ttl)
    .run();
  await db
    .prepare(
      "DELETE FROM enrollment_invitations WHERE expires_at < ? AND (used_at IS NULL OR used_at < ?)",
    )
    .bind(now, now - 2592000)
    .run();
  return reply({ invitation_token: token, expires_at: now + ttl }, 201);
}
async function enroll(db, d) {
  const token = d.invitation_token,
    pem = d.public_key_pem;
  if (
    typeof token !== "string" ||
    token.length < 32 ||
    token.length > 256 ||
    !/^[A-Za-z0-9_-]+$/.test(token) ||
    typeof pem !== "string" ||
    pem.length > 4096
  )
    throw new RegistryError("invalid enrollment request");
  const kid = await fingerprint(pem),
    digest = hex(await crypto.subtle.digest("SHA-256", enc.encode(token))),
    now = Math.floor(Date.now() / 1000),
    id = crypto.randomUUID().replace(/-/g, "");
  const rs = await db.batch([
    db
      .prepare(
        "UPDATE enrollment_invitations SET used_at=? WHERE token_digest=? AND used_at IS NULL AND expires_at>?",
      )
      .bind(now, digest, now),
    db
      .prepare(
        "INSERT INTO nodes(node_id,public_key_pem,key_id,created_at,updated_at) SELECT ?,?,?,?,? WHERE changes()=1",
      )
      .bind(id, pem, kid, now, now),
    db
      .prepare(
        "INSERT INTO lifecycle_events(node_id,event_type,occurred_at,details_json) SELECT ?,'enrolled',?,? WHERE changes()=1",
      )
      .bind(id, now, JSON.stringify({ key_id: kid })),
  ]);
  if (rs[0]?.meta?.changes !== 1 || rs[1]?.meta?.changes !== 1)
    throw new RegistryError(
      "invalid or expired enrollment invitation, or public key already registered",
    );
  return reply({ node_id: id }, 201);
}
function strictIntegerLexemes(raw) {
  const re =
    /"(protocol_version|sample_count|answer_count|status_code|ttl_seconds)"\s*:\s*(-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?)/g;
  for (const m of raw.matchAll(re)) {
    if (!/^-?(?:0|[1-9]\d*)$/.test(m[2]) || !Number.isSafeInteger(Number(m[2])))
      throw new RegistryError(m[1] + " must be a safe JSON integer");
  }
}
async function submit(db, r, raw) {
  strictIntegerLexemes(raw);
  const keys = [
    "protocol_version",
    "node_id",
    "issued_at",
    "expires_at",
    "measurements",
    "key_id",
    "signature",
  ].sort();
  if (
    !r ||
    typeof r !== "object" ||
    Array.isArray(r) ||
    Object.keys(r).sort().join("|") !== keys.join("|")
  )
    throw new RegistryError("unexpected or missing signed-report fields");
  const p = Object.fromEntries(
      [
        "protocol_version",
        "node_id",
        "issued_at",
        "expires_at",
        "measurements",
      ].map((k) => [k, r[k]]),
    ),
    { issued, expires } = validate(p),
    encoded = canonical(r);
  if (encoded.length > MAX_BODY)
    throw new RegistryError("signed report exceeds 64 KiB");
  const now = Date.now() / 1000;
  if (issued - now > CLOCK_SKEW || now - expires > CLOCK_SKEW)
    throw new RegistryError("report is outside its validity window");
  const node = await db
    .prepare(
      "SELECT public_key_pem,key_id,revoked_at FROM nodes WHERE node_id=?",
    )
    .bind(r.node_id)
    .first();
  if (!node) throw new RegistryError("unknown node");
  if (node.revoked_at !== null) throw new RegistryError("node is revoked");
  if (r.key_id !== node.key_id)
    throw new RegistryError(
      "report key fingerprint does not match registered key",
    );
  if (!(await verify(node.public_key_pem, canonical(p), b64(r.signature))))
    throw new RegistryError("invalid report signature");
  await rate(db, "node:" + r.node_id, 60);
  const digest = hex(await crypto.subtle.digest("SHA-256", encoded)),
    id = crypto.randomUUID().replace(/-/g, ""),
    received = Math.floor(now);
  try {
    await db.batch([
      db
        .prepare(
          "INSERT INTO reports(report_id,node_id,digest,issued_at,received_at,report_json) VALUES(?,?,?,?,?,?)",
        )
        .bind(
          id,
          r.node_id,
          digest,
          r.issued_at,
          received,
          new TextDecoder().decode(encoded),
        ),
      db
        .prepare(
          "INSERT INTO lifecycle_events(node_id,event_type,occurred_at,details_json) VALUES(?,'report_accepted',?,?)",
        )
        .bind(r.node_id, received, JSON.stringify({ report_id: id })),
    ]);
  } catch {
    throw new RegistryError("duplicate report or report could not be stored");
  }
  return reply({ report_id: id }, 201);
}
async function rotate(db, id, d, raw) {
  strictIntegerLexemes(raw);
  if (!NODE.test(id)) return err("not found", 404);
  const s = d.statement,
    pem = d.new_public_key_pem;
  if (
    !s ||
    typeof s !== "object" ||
    Array.isArray(s) ||
    typeof pem !== "string" ||
    pem.length > 4096
  )
    throw new RegistryError("invalid rotation request");
  const node = await db
    .prepare(
      "SELECT public_key_pem,key_id,revoked_at FROM nodes WHERE node_id=?",
    )
    .bind(id)
    .first();
  if (!node || node.revoked_at !== null)
    throw new RegistryError("unknown or revoked node");
  const kid = await fingerprint(pem),
    ks = [
      "protocol_version",
      "node_id",
      "old_key_id",
      "new_key_id",
      "issued_at",
      "signature",
    ].sort();
  if (
    Object.keys(s).sort().join("|") !== ks.join("|") ||
    s.protocol_version !== 2 ||
    s.node_id !== id ||
    s.old_key_id !== node.key_id ||
    s.new_key_id !== kid
  )
    throw new RegistryError("invalid credential rotation statement");
  const issued = time(s.issued_at, "issued_at"),
    now = Date.now() / 1000;
  if (issued - now > CLOCK_SKEW || now - issued > ROTATION_WINDOW)
    throw new RegistryError("rotation proof has expired");
  const signed = Object.fromEntries(
    [
      "protocol_version",
      "node_id",
      "old_key_id",
      "new_key_id",
      "issued_at",
    ].map((k) => [k, s[k]]),
  );
  if (!(await verify(node.public_key_pem, canonical(signed), b64(s.signature))))
    throw new RegistryError("invalid credential-rotation signature");
  await rate(db, "node:" + id, 60);
  const res = await db.batch([
    db
      .prepare(
        "UPDATE nodes SET public_key_pem=?,key_id=?,updated_at=? WHERE node_id=? AND key_id=? AND revoked_at IS NULL",
      )
      .bind(pem, kid, Math.floor(now), id, node.key_id),
    db
      .prepare(
        "INSERT INTO lifecycle_events(node_id,event_type,occurred_at,details_json) SELECT ?,'key_rotated',?,? WHERE changes()=1",
      )
      .bind(id, Math.floor(now), JSON.stringify({ key_id: kid })),
  ]);
  if (res[0]?.meta?.changes !== 1)
    throw new RegistryError("credential changed concurrently; retry");
  return reply({ key_id: kid });
}
async function adminAction(db, id, action, d) {
  if (!NODE.test(id)) return err("not found", 404);
  const node = await db
    .prepare("SELECT revoked_at FROM nodes WHERE node_id=?")
    .bind(id)
    .first();
  if (!node) throw new RegistryError("unknown node");
  const now = Math.floor(Date.now() / 1000);
  if (action === "revoke") {
    const reason = d.reason_code ?? "operator_request";
    if (
      ![
        "operator_request",
        "security_incident",
        "abuse",
        "policy_violation",
      ].includes(reason)
    )
      throw new RegistryError("invalid revocation reason code");
    if (node.revoked_at === null)
      await db.batch([
        db
          .prepare(
            "UPDATE nodes SET revoked_at=?,updated_at=? WHERE node_id=? AND revoked_at IS NULL",
          )
          .bind(now, now, id),
        db
          .prepare(
            "INSERT INTO lifecycle_events(node_id,event_type,occurred_at,details_json) SELECT ?,'revoked',?,? WHERE changes()=1",
          )
          .bind(id, now, JSON.stringify({ reason_code: reason })),
      ]);
    return reply({ revoked: true });
  }
  const count = await db
    .prepare("SELECT COUNT(*) AS count FROM reports WHERE node_id=?")
    .bind(id)
    .first();
  await db.batch([
    db.prepare("DELETE FROM reports WHERE node_id=?").bind(id),
    db
      .prepare(
        "UPDATE nodes SET revoked_at=COALESCE(revoked_at,?),updated_at=? WHERE node_id=?",
      )
      .bind(now, now, id),
    db
      .prepare(
        "INSERT INTO lifecycle_events(node_id,event_type,occurred_at,details_json) VALUES(?,'contributions_deleted',?,?)",
      )
      .bind(id, now, JSON.stringify({ deleted_report_count: count.count })),
  ]);
  return reply({ deleted_reports: count.count });
}
async function summary(db) {
  const [n, r, l] = await Promise.all([
    db
      .prepare("SELECT COUNT(*) AS count FROM nodes WHERE revoked_at IS NULL")
      .first(),
    db.prepare("SELECT COUNT(*) AS count FROM reports").first(),
    db.prepare("SELECT MAX(received_at) AS latest FROM reports").first(),
  ]);
  return reply({
    version: 1,
    active_nodes: n.count,
    report_count: r.count,
    latest_report_at: l.latest,
  });
}
async function reports(db, url) {
  const raw = url.searchParams.get("limit") || "50";
  if (!/^\d+$/.test(raw) || Number(raw) < 1 || Number(raw) > 100)
    throw new RegistryError("limit must be an integer from 1 to 100");
  const limit = Number(raw),
    cursor = url.searchParams.get("cursor");
  let q;
  if (cursor) {
    if (!NODE.test(cursor)) throw new RegistryError("invalid report cursor");
    const a = await db
      .prepare("SELECT received_at,report_id FROM reports WHERE report_id=?")
      .bind(cursor)
      .first();
    if (!a) throw new RegistryError("unknown report cursor");
    q = await db
      .prepare(
        "SELECT report_id,node_id,issued_at,received_at,report_json FROM reports WHERE received_at < ? OR (received_at=? AND report_id<?) ORDER BY received_at DESC,report_id DESC LIMIT ?",
      )
      .bind(a.received_at, a.received_at, a.report_id, limit + 1)
      .all();
  } else
    q = await db
      .prepare(
        "SELECT report_id,node_id,issued_at,received_at,report_json FROM reports ORDER BY received_at DESC,report_id DESC LIMIT ?",
      )
      .bind(limit + 1)
      .all();
  const more = q.results.length > limit,
    page = q.results
      .slice(0, limit)
      .map((x) => ({
        report_id: x.report_id,
        node_id: x.node_id,
        issued_at: x.issued_at,
        received_at: x.received_at,
        report: JSON.parse(x.report_json),
      }));
  return reply({
    version: 1,
    reports: page,
    next_cursor: more ? page[page.length - 1].report_id : null,
  });
}
async function adminDatabaseHealth(env) {
  if (!env.DB) return err("database binding unavailable", 503);
  const required = [
    "enrollment_invitations",
    "lifecycle_events",
    "nodes",
    "rate_windows",
    "reports",
  ];
  const result = await env.DB.prepare(
    "SELECT name FROM sqlite_master WHERE type='table' AND name IN (?,?,?,?,?) ORDER BY name",
  )
    .bind(...required)
    .all();
  const tables = (result.results || []).map((x) => x.name);
  const missing = required.filter((x) => !tables.includes(x));
  return reply({
    status: "ok",
    database: "connected",
    schema_ready: missing.length === 0,
    tables,
    missing,
  });
}
async function handle(req, env) {
  const u = new URL(req.url),
    p = u.pathname,
    m = req.method;
  if (m === "OPTIONS")
    return new Response(null, {
      status: 204,
      headers: {
        "access-control-allow-origin": "https://graveeatermadison.github.io",
        "access-control-allow-methods": "GET, POST, OPTIONS",
        "access-control-allow-headers": "Content-Type, Authorization",
        "access-control-max-age": "86400",
        vary: "Origin",
      },
    });
  if (m === "GET" && p === "/health")
    return reply({
      status: "ok",
      service: "atlas-community-registry",
      protocol: 2,
      backend: "cloudflare-workers-d1",
      registry_enabled: env.REGISTRY_ENABLED === "true",
    });
  if (m === "GET" && p === "/admin/health") {
    if (!(await isAdmin(req, env))) return err("unauthorized", 401);
    await rate(env.DB, "admin-health", 30);
    return adminDatabaseHealth(env);
  }
  if (env.REGISTRY_ENABLED !== "true" && p.startsWith("/v1/"))
    return err(
      "community registry disabled pending operational launch approval",
      503,
    );
  const known =
    (m === "GET" &&
      ["/v1/registry", "/v1/reports", "/v1/revocations"].includes(p)) ||
    (m === "POST" &&
      (p === "/v1/invitations" ||
        p === "/v1/enroll" ||
        p === "/v1/reports" ||
        /^\/v1\/nodes\/[^/]+\/(?:rotate|revoke|delete)$/.test(p)));
  if (!known) return err("not found", 404);
  if (typeof env.RATE_LIMIT_SECRET !== "string" || env.RATE_LIMIT_SECRET.length < 32) {
    return err("per-client rate-limit secret is not configured", 503);
  }
  await enforceRequestRateLimits(env.DB, req, env.RATE_LIMIT_SECRET);
  const admin = await isAdmin(req, env);
  if (m === "GET" && p === "/v1/registry") return summary(env.DB);
  if (m === "GET" && p === "/v1/reports") return reports(env.DB, u);
  if (m === "GET" && p === "/v1/revocations") {
    const x = await env.DB.prepare(
      "SELECT node_id,revoked_at FROM nodes WHERE revoked_at IS NOT NULL ORDER BY node_id",
    ).all();
    return reply({ version: 1, revoked_nodes: x.results });
  }
  if (m !== "POST") return err("not found", 404);
  const d = await body(req);
  if (p === "/v1/invitations") {
    if (!admin) return err("unauthorized", 401);
    return makeInvitation(env.DB, d, d.__raw);
  }
  if (p === "/v1/enroll") return enroll(env.DB, d);
  if (p === "/v1/reports") return submit(env.DB, d.report, d.__raw);
  const a = p.split("/").filter(Boolean);
  if (a.length === 4 && a[0] === "v1" && a[1] === "nodes" && a[3] === "rotate")
    return rotate(env.DB, a[2], d, d.__raw);
  if (
    a.length === 4 &&
    a[0] === "v1" &&
    a[1] === "nodes" &&
    ["revoke", "delete"].includes(a[3])
  ) {
    if (!admin) return err("unauthorized", 401);
    return adminAction(env.DB, a[2], a[3], d);
  }
  return err("not found", 404);
}
export default {
  async fetch(req, env) {
    try {
      return await handle(req, env);
    } catch (e) {
      if (e instanceof RateLimitError) return err(e.message, 429);
      if (e instanceof RegistryError) return err(e.message, 400);
      if (e && e.status) return err(e.message, e.status);
      console.error("ATLAS registry internal error", e?.name || "Error");
      return err("internal server error", 500);
    }
  },
};

export { canonical, validate, fingerprint, verify };
