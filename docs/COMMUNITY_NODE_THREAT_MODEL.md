# ATLAS Community Node Threat Model (M3 preview)

**Status:** protocol and SQLite registry implementation preview. Public enrollment is disabled operationally; no production service has been deployed or independently reviewed.

## Security objectives

- Participation is explicit, voluntary and operator-controlled.
- Every accepted report is attributable to a registered Ed25519 public key.
- Operators can rotate credentials, revoke a node and delete stored report contributions.
- Reports contain only bounded aggregate summaries; no browsing history, URLs, request bodies, DNS query names, page contents, cookies, credentials or user payloads.
- Contributor code is never executed by the central registry.

## Trust boundaries and actors

- **Node operator:** creates and protects the private key and explicitly chooses to enroll.
- **Node helper:** generates a key and signs a prepared report. It does not run probes, install a daemon, schedule itself, open listeners or upload telemetry.
- **Registry service:** verifies signatures, stores signed report envelopes and maintains active keys, revocation state and lifecycle events.
- **Deployment perimeter:** TLS reverse proxy, firewall, service account, secret manager, persistent database, backup and monitoring. These are operator responsibilities and are not provisioned by this repository.
- **Public consumers:** can retrieve the revocation feed. Report data is not currently exposed through a public query API.

## Report protocol

Reports use canonical UTF-8 JSON (sorted keys, compact separators, no NaN) and Ed25519 signatures. The key fingerprint is SHA-256 over the raw Ed25519 public key. The verifier checks the signature, key fingerprint, protocol version, timestamp window, report expiry, strict field allowlist, 64 KiB size limit, 100-measurement limit and active registry state.

Each measurement uses an opaque registry target ID. Hostnames, URLs, DNS query names, request bodies and user payloads are not accepted. Measurement values are bounded numeric/boolean fields; TLS version is a small allowlist. Unknown fields are rejected.

## Credential lifecycle

1. Operator creates a local Ed25519 key pair; private-key file permissions are set to 0600 on POSIX.
2. Enrollment is gated by a separate bearer token and stores only the public key. The current enrollment token is reusable and must be treated as a temporary bootstrap control, not a production invitation system.
3. Report uploads are accepted only when signed by the currently registered key. Duplicate signed report envelopes are rejected by a unique digest.
4. Rotation is authorized by a signature from the currently registered key over the replacement key fingerprint and node ID; registry update is transactional.
5. An admin bearer token can revoke a node. Revoked nodes cannot submit reports or rotate credentials.
6. An admin bearer token can delete stored report JSON. Minimal lifecycle audit metadata remains (opaque node ID, event type, timestamp and deletion count); backups and external copies require separate retention/deletion controls.

## Storage and abuse controls

- SQLite transactions serialize registry state changes and enforce unique report digests.
- Persistent fixed-window rate counters provide a shared service ceiling and per-node report/rotation ceilings.
- Request bodies are capped at 64 KiB and POST requests require Content-Length.
- The service does not store client IP addresses.
- Database, lifecycle audit and rate counters are persistent; operators must protect and back them up.
- Current rate limiting is not distributed and does not replace reverse-proxy per-client limits, bot protection, alerting or abuse response.

## Threats and mitigations

| Threat | Current mitigation | Remaining production work |
|---|---|---|
| Forged or altered report | Ed25519 signature, active-key match and strict schema | Independent cryptographic and implementation review |
| Duplicate replay | Unique digest of signed envelope | Distributed idempotency and load testing if multi-instance |
| Stolen key | Old-key-signed rotation; operator revocation | Recovery path for lost keys, compromise response and user-facing rotation UX |
| Stale report | Issue/expiry checks and one-hour maximum lifetime | Clock monitoring and policy review |
| Payload exfiltration | Allowlisted aggregate values and opaque target IDs | Independent privacy review and continuous schema governance |
| Resource exhaustion | Body/count bounds and SQLite rate windows | Reverse-proxy per-client limits, queue/DB limits, monitoring and capacity tests |
| Database compromise | No client IPs or raw traffic payloads stored | Encryption-at-rest, least privilege, encrypted backups and restore drills |
| Malicious node code | Registry never executes contributor code | Keep this boundary in future designs |
| Service interception | App defaults to loopback | Production TLS reverse proxy, firewall and hardened host |

## Mandatory gates before public enrollment

- Independent security/privacy review, penetration tests, fuzzing and load tests.
- Single-use enrollment invitations, scoped admin roles and MFA/SSO.
- TLS, firewall, least-privilege host, secrets management and operational monitoring.
- Encrypted backups, tested restores, disaster recovery and backup expiry/deletion policy.
- Signed reproducible agent releases, SBOM and provenance.
- Public consent/terms, retention policy, abuse contact and incident response process.
- End-to-end staging demonstration of enrollment, report acceptance, key rotation, revocation and deletion.

No public node should be invited and no real community telemetry should be accepted until these gates are reviewed and signed off.

## Non-goals

No probe deanonymization, user tracking, browser instrumentation, traffic interception, arbitrary target scanning, remote shell, central code execution or collection of page contents/user payloads.
