# ATLAS Community Node Threat Model (M3 draft)

**Status:** protocol foundation; not a production enrollment service. Community nodes are not yet accepted for live contribution.

## Security objectives

- Participation is explicit, voluntary and operator-controlled.
- Every accepted report is attributable to a registered node key and cryptographically verifiable.
- Operators can rotate credentials and have a node identity revoked.
- Reports contain only bounded measurement summaries; no browsing history, URLs, request bodies, DNS query names, page contents, cookies, credentials or user payloads.
- A compromised node cannot execute code on the central collector or publish arbitrary files.

## Trust boundaries and actors

- **Node operator:** controls the host, chooses whether to run the helper and protects the private key.
- **Node agent:** local helper that generates an Ed25519 identity and signs a prepared report. It does not install a daemon, schedule itself, open listeners, or upload data.
- **Registry/verifier:** future service operated separately from the static site. It must maintain the active public key for each opaque node ID and a revocation list.
- **Public consumers:** can verify report signatures against the published registry state.

## Report protocol

Reports use canonical UTF-8 JSON (sorted keys, compact separators, no NaN) and Ed25519 signatures. The key fingerprint is SHA-256 over the raw Ed25519 public key. A verifier must check the signature, key fingerprint, protocol version, timestamp window, report expiry, schema allowlist, size limit and revocation state before accepting a report.

Reports are limited to 64 KiB, 100 measurements and a one-hour maximum lifetime. Each measurement uses an opaque pre-registered target identifier; target hostnames and URLs are not accepted. Only a small allowlist of numeric/boolean summaries is permitted. Unknown fields are rejected rather than silently retained.

## Credential lifecycle

1. The operator creates a local key pair; the private key is written with owner-only permissions.
2. The public key is registered out of band after operator consent and verification.
3. Rotation is authorized by a signature from the currently registered key over the replacement key fingerprint and node ID.
4. The registry must atomically replace the active key and retain an auditable rotation event.
5. Revocation is an operator or maintainer action recorded in a versioned registry. Verifiers must reject revoked node IDs immediately; revocation must not depend on a node being online.

The current library implements key generation, signed reports, rotation proofs and verifier-side denylist checks. It does not yet provide the registry service, enrollment UX, publication pipeline, deletion workflow or operational revocation endpoint.

## Threats and mitigations

| Threat | Mitigation in this phase | Remaining work |
|---|---|---|
| Forged or altered report | Ed25519 signature over canonical payload | Registry-backed public verification |
| Stolen/rotated key | Old-key-signed rotation proof; private key mode 0600 | Recovery and compromised-key revocation process |
| Replayed/stale report | Issued/expiry timestamps and short lifetime | Server-side nonce/idempotency store |
| Payload exfiltration | Strict allowlist, opaque target IDs, no URL/body fields | Independent privacy review and schema governance |
| Resource exhaustion | 64 KiB / 100-item bounds | Ingestion rate limits and quotas |
| Malicious node code | No central execution of contributor code | Sandboxed measurement runner, if ever introduced |
| Network abuse | This helper performs no network activity | Egress policy and abuse response before live probes |

## Operational requirements before live enrollment

- Publish reproducible, signed agent builds and a software bill of materials.
- Pin and review build dependencies; publish provenance and release checksums.
- Operate enrollment, key rotation, revocation and contribution deletion endpoints.
- Enforce per-node and per-IP rate limits, bounded queues and strict egress allowlists.
- Publish abuse-report handling and an incident response contact.
- Complete independent security and privacy review.
- Demonstrate operator verification, revocation and deletion end-to-end.

## Non-goals

No probe deanonymization, user tracking, browser instrumentation, traffic interception, arbitrary target scanning, remote shell, central code execution, or collection of page contents/user payloads.
