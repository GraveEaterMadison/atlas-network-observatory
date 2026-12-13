# ATLAS roadmap

Milestones are complete only when implementation, tests and acceptance criteria exist.

## M0 — Public-data foundation
- [x] Public RIPE Atlas connected-probe census
- [x] RIPEstat ASN overview ingestion
- [x] Versioned JSON schema and SHA-256 snapshot digest
- [x] Last-known-good protection against empty or partial upstream results
- [x] Static public website and downloadable snapshots
- [x] CI, scheduled refresh, security audit and Dependabot

## M1 — Temporal network intelligence
- [x] Temporal deltas for public probe state, country and ASN changes
- [x] RIPEstat routing status and announced-prefix snapshots
- [x] Event model distinguishing source change, observation gap and inferred anomaly
- [x] Confidence and coverage fields for every derived claim
- [x] Queryable historical JSON API and CSV export

## M2 — Reproducible measurement registry
- [x] Catalogue existing public RIPE Atlas measurements
- [x] Measurement metadata and methodology registry
- [x] Ping latency/loss summaries with sample counts, observed probe IDs and explicit query windows
- [x] Read-only collection; no measurements created

## M3 — Community node protocol and registry

**Implemented foundation**
- [x] Explicit local key generation and Ed25519-signed canonical reports
- [x] Strict allowlist, opaque target IDs, report size/count/expiry bounds
- [x] Old-key-authorized credential rotation proofs
- [x] SQLite registry with active public-key state and transactional report persistence
- [x] Duplicate-report detection and persistent global/per-node rate windows
- [x] Authenticated operator enrollment and revocation/deletion endpoints
- [x] Public revocation feed and report deletion operation
- [x] Threat model and operational deployment/launch guide

**Still required before production enrollment**
- [x] Single-use, expiring enrollment invitations; only token digests are stored
- [ ] Scoped operator roles and MFA/SSO through a trusted identity provider
- [ ] Independent security and privacy review; penetration/fuzz/load testing
- [ ] Proxy-level per-client rate limits, abuse monitoring, alerting and incident response
- [x] Example hardened systemd unit, loopback Gunicorn config and Nginx TLS/OIDC/per-client-rate-limit templates
- [ ] Provision and validate production host, TLS reverse proxy, firewall, secrets manager and least-privilege service account
- [ ] Encrypted backup, restore drills, disaster recovery and backup-expiry deletion policy
- [ ] Reproducible signed agent builds, SBOM and provenance attestations
- [ ] Public consent/terms, abuse contact, privacy and retention policy
- [ ] Operational sign-off verifying enrollment, rotation, revocation and deletion on staging

**Status:** implementation preview only. Do not enroll public nodes or accept real telemetry yet. A passing repository CI run does not certify deployed infrastructure. See [Community Registry Operations](docs/COMMUNITY_REGISTRY_OPERATIONS.md) and [Threat Model](docs/COMMUNITY_NODE_THREAT_MODEL.md).

## M4 — Multi-vantage investigations
- [ ] Compare DNS answers across independent nodes
- [ ] Compare TLS and HTTP reachability without collecting page contents
- [ ] Detect route and reachability divergence using public BGP data
- [ ] Separate local, resolver, transit and destination failures where evidence allows

## M5 — Public research platform
- [ ] Stable versioned API and bulk exports
- [ ] Research notebooks and reproducibility bundles
- [ ] Data-quality reports, coverage gaps and uncertainty intervals
- [ ] Governance process for datasets, corrections and node participation

## Non-goals
- No probe deanonymization or coordinate refinement.
- No user tracking, advertising profiles or sale of measurement data.
- No unsupported censorship attribution.
- No arbitrary contributor code execution on central infrastructure.
