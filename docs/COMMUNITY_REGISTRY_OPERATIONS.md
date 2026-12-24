# Community registry operations (Cloudflare Worker + D1)

## Scope and launch status

The registry verifies Ed25519-signed aggregate reports, stores them transactionally, rejects duplicate report digests, supports key rotation, revocation and contribution deletion, and issues short-lived single-use enrollment invitations. It does not execute contributor code, run probes, or collect browser history, URLs, DNS query names, page contents, request bodies, cookies, credentials or end-user traffic.

The Cloudflare Worker is deployed as a hosting target. Registry operations are implemented but fail closed unless the Worker variable `REGISTRY_ENABLED=true` is explicitly set. Keep it unset until the external deployment, independent review and operational acceptance gates below are completed. CI success does not certify the deployed host.

## Cloudflare runtime

- Worker: `https://atlas-network-observatory.zeroyogurt.workers.dev`
- D1 database binding: `DB` → `atlas-community-registry`
- Wrangler configuration: `wrangler.jsonc`
- D1 migrations: `migrations/0001_registry.sql` and `migrations/0002_registry_indexes.sql`
- Apply migration 0002 in the Cloudflare D1 Console before enabling registry operations. It adds unique key-fingerprint enforcement and the public-feed pagination index.
- Set the Worker variable `REGISTRY_ENABLED=true` only after every launch gate below is signed off. Without it, every `/v1/*` route returns HTTP 503 while `/health` remains available.
- Set `ATLAS_ADMIN_TOKEN` as a Worker secret (minimum 32 random characters). Set `RATE_LIMIT_SECRET` as a separate Worker secret (minimum 32 random characters); it is the HMAC key for per-client rate buckets. The Worker uses Cloudflare's platform-provided `CF-Connecting-IP`, stores only a keyed digest as the bucket identifier, and never persists the raw address. Rotating this secret resets active client buckets. Never put it in Git or chat. Operator routes must additionally be protected by Cloudflare Access with MFA and a narrowly scoped allowlist before launch.
- Public read routes: `GET /v1/registry`, `GET /v1/reports?limit=50&cursor=...`, and `GET /v1/revocations`.
- Write routes: `POST /v1/enroll` requires a one-time invitation; `POST /v1/reports` requires a valid Ed25519 signature; `POST /v1/nodes/{id}/rotate` requires an old-key signature. Invitation creation, revocation and deletion require the admin bearer secret.
- The Worker uses protocol version 2 with RFC 8785 canonical JSON for Ed25519 signatures. The Python agent and verifier use the `rfc8785` package so both runtimes sign identical bytes. Numeric measurement values are bounded to the JavaScript safe-integer range for cross-runtime consistency.

## Legacy self-hosted Python runtime

Python 3.12 is used in CI. Install the project dependencies in a virtual environment:

    python -m venv .venv
    . .venv/bin/activate
    python -m pip install -r requirements.txt

Provision a long random admin bearer token using a protected secret manager. Do not put secrets in source control, shell history, logs or web-accessible files. Configure:

- `ATLAS_ADMIN_TOKEN`: required admin API secret (minimum 32 characters).
- `ATLAS_REGISTRY_DB`: persistent SQLite path, e.g. `/var/lib/atlas/registry.sqlite3`.

Run Gunicorn with the checked-in loopback-only configuration:

    gunicorn --config gunicorn.conf.py community.server:application

The development-only `python -m community.server` entrypoint uses the standard-library server and must not be exposed publicly.

The repository includes example deployment files under `deploy/`:

- `atlas-registry.service`: systemd unit with a dedicated unprivileged service account, state directory and filesystem/kernel hardening.
- `nginx-http-context.conf`: per-client request-rate zone; include inside Nginx's `http {}` block.
- `nginx-atlas-registry.conf`: HTTP-to-HTTPS redirect, TLS virtual host, per-IP limits and OIDC/MFA authorization for operator routes.
- `atlas-proxy-headers.conf`: common reverse-proxy headers and timeouts.

Install the systemd unit as `/etc/systemd/system/atlas-registry.service`, create `/etc/atlas/registry.env` readable only by root with `ATLAS_ADMIN_TOKEN` and `ATLAS_REGISTRY_DB=/var/lib/atlas/registry.sqlite3`, and deploy the application at `/opt/atlas` with its virtual environment. Install the Nginx snippets in the paths referenced by the sample, configure the identity proxy at `127.0.0.1:4180` with MFA enforced by the identity provider, replace the example hostname/certificate paths, then validate the configuration before enabling either service. These are templates: they must be adapted and tested on the target host; this repository has not deployed them.

## Required perimeter

- Terminate TLS at a maintained reverse proxy; redirect HTTP to HTTPS and enable modern TLS.
- Firewall Gunicorn so only the local reverse proxy can reach `127.0.0.1:8765`.
- Put the admin API behind an authenticated access proxy with OIDC/MFA or mTLS. The bearer token is an additional control, not a substitute for MFA or role-based access control.
- Apply per-client/IP request and connection limits at the trusted edge. The Worker uses Cloudflare's platform-provided `CF-Connecting-IP` only for a keyed rate-limit bucket; do not trust arbitrary `X-Forwarded-For` or other client-supplied forwarding headers.
- Use a dedicated unprivileged OS account, read-only application checkout, writable database directory only, and timely host security updates.
- Keep the admin token in a secrets manager, rotate it, restrict it to a small operator group and never log it.
- Use persistent local storage with validated SQLite locking semantics. Do not assume network filesystems are safe for SQLite.
- Back up the database encrypted, test restores, monitor disk capacity and service health, and define backup expiry.
- Do not expose database files, backups, private node keys or environment files through static hosting.

## API

- `GET /health`: process health and registry-enabled flag.
- `GET /v1/registry`: privacy-minimal public counts (active nodes, report count and latest report time).
- `GET /v1/reports`: paginated public signed aggregate reports; `limit` is 1–100 and `cursor` is the previous page's final report ID.
- `GET /v1/revocations`: public versioned list of revoked opaque node IDs.
- `POST /v1/invitations`: admin bearer token; optional `ttl_seconds` from 60 to 604800; returns a plaintext invitation token exactly once.
- `POST /v1/enroll`: JSON `invitation_token` and `public_key_pem`; consumes the invitation and returns an opaque node ID. No reusable enrollment secret exists.
- `POST /v1/reports`: signed report envelope; validates signature, active registered key, report time bounds and duplicate digest.
- `POST /v1/nodes/{node_id}/rotate`: old-key-signed rotation statement and replacement public key.
- `POST /v1/nodes/{node_id}/revoke`: admin bearer token; optional controlled reason code.
- `POST /v1/nodes/{node_id}/delete`: admin bearer token; deletes stored report contributions and revokes the node.

Invitation tokens are generated from cryptographically secure randomness; only their SHA-256 digests are persisted. They expire within at most seven days and can be redeemed once. The plaintext token is returned once by the invitation endpoint and must be delivered securely.

POST requests require a declared content length, `application/json` content type and a body no larger than 64 KiB. Responses are JSON with `no-store` headers. A per-client ceiling of 120 requests/minute is applied before the service-wide ceiling of 600 requests/minute; verified nodes also have a 60 report/rotation operations-per-minute limit. Client bucket identifiers are HMAC-derived using `RATE_LIMIT_SECRET`; raw IP addresses are not persisted. Unknown node IDs do not create per-node rate-limit rows, and invalid signatures do not consume a node's quota. These are single-database controls, not substitutes for edge WAF/bot protection or a distributed rate limiter.

## Deletion and retention

The delete endpoint removes all stored report JSON for the node and revokes it to prevent further submissions. It retains the opaque node record and minimal lifecycle audit metadata (node ID, event type, timestamp and deletion count). This is not erasure of backups or external copies. The privacy policy must define audit retention and backup expiry; operators must expire backups accordingly.

## Mandatory gates before enabling registry operations

1. Independent security and privacy review of the code, protocol and deployment.
2. Admin MFA/SSO and scoped operator roles through a trusted identity-aware proxy; documented secret rotation and operator audit.
3. Proxy-level per-client abuse controls, DB capacity limits, alerting and incident response.
4. Encrypted backup/restore drills, disaster recovery objectives and backup deletion/expiry policy.
5. Reproducible signed agent releases, SBOM and provenance attestations.
6. Public consent/terms, abuse contact, privacy/retention policy and a contribution deletion request workflow.
7. Staging load tests, fuzz/property tests and penetration testing, including credential recovery and rotation.
8. End-to-end staging verification of TLS, firewall, secret handling, DB permissions, log redaction, monitoring, enrollment, report acceptance, rotation, revocation and deletion.

Do not set `REGISTRY_ENABLED=true`, invite community nodes or accept real telemetry until these gates have an accountable owner and are signed off. A passing repository CI run does not certify deployed infrastructure.
