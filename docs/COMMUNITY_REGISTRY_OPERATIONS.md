# Community registry operations (M3 preview)

## Scope and status

The registry service adds operator-token-gated enrollment, Ed25519 report verification, persistent duplicate detection, node-key rotation, revocation publication, operator-triggered contribution deletion and SQLite-backed request throttles. It stores aggregate signed reports only. It does not run probes or collect browser, DNS-query, URL, request-body or end-user traffic data.

This service is **not approved for public launch yet**. Before accepting real contributors, complete the deployment and independent review gates below. The default service binds to loopback and the standard-library server is development-only.

## Runtime

Python 3.12 is used in CI. Install pinned project runtime requirements in a virtual environment, then run Gunicorn:

    python -m venv .venv
    . .venv/bin/activate
    python -m pip install -r requirements.txt
    export ATLAS_ADMIN_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
        export ATLAS_REGISTRY_DB=/var/lib/atlas/registry.sqlite3
    gunicorn --bind 127.0.0.1:8765 --workers 2 --timeout 15 community.server:application

Provide secrets through a service manager's protected environment/secret store, not shell history, source control, web server config exposed to users, or logs. Keep the database on persistent storage owned by the service account with restrictive filesystem permissions. Do not use a network filesystem unless SQLite locking semantics have been validated.

## Required perimeter

- Put Gunicorn behind a maintained TLS reverse proxy; redirect HTTP to HTTPS and enable modern TLS.
- Firewall the Gunicorn port so only the local proxy can reach it. Never bind the app directly to a public interface.
- Apply request/connection limits at the proxy as well as the application's body and node throttles.
- Configure proxy header handling explicitly; the app does not trust forwarded client-IP headers.
- Use a dedicated unprivileged OS account, read-only application checkout, writable database directory only, and host security updates.
- Protect the admin bearer token with a secrets manager, rotate it, restrict it to a small operator group, and place the admin API behind an authenticated access proxy (OIDC/MFA or mTLS). The application token is a second control, not a substitute for MFA or role-based access control.
- Create one-time invitations through the admin API. Only a SHA-256 digest is stored; the plaintext invitation is returned once, expires within at most seven days, and can be redeemed once.
- Back up the SQLite database encrypted, test restores, monitor disk capacity and service health, and define retention.
- Do not expose database files, backups, private node keys or environment files through static hosting.

## API

- `GET /health`: process health.
- `GET /v1/revocations`: public versioned list of revoked opaque node IDs.
- `POST /v1/invitations`: admin bearer token; optional `ttl_seconds` (60–604800); returns a one-time invitation token exactly once.
- `POST /v1/enroll`: JSON `invitation_token` and `public_key_pem`; consumes the invitation and returns an opaque node ID. No reusable enrollment secret exists.
- `POST /v1/reports`: signed report envelope; validates signature, registered active key, report time bounds and duplicate digest.
- `POST /v1/nodes/{node_id}/rotate`: old-key-signed rotation statement and new public key; no admin token because proof of possession authorizes the transition.
- `POST /v1/nodes/{node_id}/revoke`: admin bearer token; optional controlled reason code.
- `POST /v1/nodes/{node_id}/delete`: admin bearer token; deletes stored report contributions.

All POST requests require a declared content length and are limited to 64 KiB. Responses are JSON with no-store headers. Rate windows are persisted in SQLite. A coarse service-wide ceiling (600 requests/minute) and verified-node ceiling (60 accepted report/rotation operations per minute) are enforced. Unknown node IDs do not create rate-limit rows, and invalid signatures do not consume a node's quota. These are single-database controls, not a substitute for trusted-proxy per-client controls, WAF/bot protection or a distributed rate limiter.

## Deletion semantics

The delete endpoint removes all stored report JSON for the node and revokes it to prevent further submissions. The invitation endpoint creates short-lived, single-use enrollment tokens whose digests (not plaintext tokens) are persisted. It retains the opaque node record and minimal lifecycle audit event (including node ID, timestamp and number of deleted reports) to preserve abuse/security accountability. This is not an erasure of backups or external copies. A production privacy policy must define backup expiry and any legally required audit retention, and operators must expire backups accordingly.

## Before public launch

1. Independent security review and privacy review of the full service and deployment.
2. Admin MFA/SSO and scoped operator roles through a trusted identity-aware access proxy; rotate and audit the admin bearer secret.
3. Per-client abuse controls at the edge, queue/DB capacity limits, alerting and incident response.
4. Automated backup/restore drills, disaster recovery objectives and documented retention/deletion of backups.
5. Reproducible agent builds, signed releases, SBOM and provenance attestations.
6. Public terms, consent UX, abuse contact, contribution deletion request workflow and operational owner.
7. Staging load tests, fuzzing/property tests, penetration test, and security review of key recovery and rotation.
8. Verify TLS, firewall, secret handling, database permissions, logging redaction and monitoring in the actual host environment.

Do not invite community nodes or collect real telemetry until those gates are signed off. A passing CI run only verifies the repository test suite; it does not certify the deployed service.
