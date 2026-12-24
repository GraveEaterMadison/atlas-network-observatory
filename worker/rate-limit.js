export const WINDOW_SECONDS = 60;
export const CLIENT_REQUEST_LIMIT = 120;
export const GLOBAL_REQUEST_LIMIT = 600;

export class RateLimitError extends Error {}

const encoder = new TextEncoder();
const hex = (bytes) => [...new Uint8Array(bytes)]
  .map((value) => value.toString(16).padStart(2, "0"))
  .join("");

export async function clientRateSubject(request, secret) {
  if (typeof secret !== "string" || secret.length < 32) {
    throw new Error("RATE_LIMIT_SECRET must contain at least 32 characters");
  }
  const address = request.headers.get("CF-Connecting-IP");
  if (!address) return "client:unknown";
  const key = await crypto.subtle.importKey(
    "raw",
    encoder.encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const digest = await crypto.subtle.sign(
    "HMAC",
    key,
    encoder.encode("atlas-client-rate-v1:" + address),
  );
  return "client:" + hex(digest).slice(0, 32);
}

export async function rate(db, subject, limit) {
  const now = Math.floor(Date.now() / 1000);
  const windowStart = now - (now % WINDOW_SECONDS);
  const row = await db.prepare(
    "INSERT INTO rate_windows(subject,window_start,hits) VALUES(?,?,1) " +
    "ON CONFLICT(subject,window_start) DO UPDATE SET hits=hits+1 " +
    "WHERE hits < ? RETURNING hits",
  ).bind(subject, windowStart, limit).first();

  if (!row) throw new RateLimitError("rate limit exceeded");

  await db.prepare(
    "DELETE FROM rate_windows WHERE window_start < ?",
  ).bind(windowStart - WINDOW_SECONDS).run();
}

export async function enforceRequestRateLimits(db, request, secret) {
  const subject = await clientRateSubject(request, secret);
  await rate(db, subject, CLIENT_REQUEST_LIMIT);
  await rate(db, "global", GLOBAL_REQUEST_LIMIT);
}
