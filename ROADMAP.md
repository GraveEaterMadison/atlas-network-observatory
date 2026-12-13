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
- [x] Temporal deltas for public probe state, country and ASN changes (generated on each scheduled refresh)
- [x] RIPEstat routing status and announced-prefix snapshots
- [x] Event model distinguishing source change, observation gap and inferred anomaly
- [x] Confidence and coverage fields for every derived claim
- [x] Queryable historical JSON API and CSV export

Acceptance: met by digest-addressed compressed raw snapshots, two-source references on every event, and regression tests for probe and routing deltas. Historical exports are queryable through the CLI and published JSON/CSV feeds.

## M2 — Reproducible measurement registry
- [x] Catalogue existing public RIPE Atlas measurements (bounded, paginated, public-only registry)
- [x] Measurement metadata and methodology registry
- [x] Ping latency/loss summaries with packet and result sample counts, observed probe IDs and explicit 24-hour query windows
- [x] No new measurements created; collection is read-only and response sizes are bounded

Acceptance: each published summary links to its public measurement ID and records the observed probe set, exact query window, sample counts and transformation version. The registry page exposes the same provenance alongside downloadable JSON/CSV. Regression tests cover RTT units, packet-loss arithmetic, filtering of non-public measurements, missing samples and exports.

## M3 — Community node protocol
- [ ] Explicit opt-in node agent with operator-controlled local key generation
- [ ] Signed reports with canonical serialization, strict allowlist and expiry verification
- [ ] Rotating credentials with old-key authorization proofs
- [ ] Published revocation registry and contribution-deletion workflow
- [ ] Minimal telemetry; no browsing history or user payload capture
- [ ] Rate limits, egress safeguards and abuse reporting
- [ ] Reproducible builds and published threat model

**M3 foundation delivered in the current protocol branch:** local-only Ed25519 key generation and report signing, canonical JSON verification, key fingerprints, rotation proofs, report bounds/expiry, a verifier-side revocation check, protocol tests and a draft threat model. This is not production enrollment: there is no node registry, upload endpoint, deletion workflow, rate-limited ingestion service, egress-controlled measurement runner or reproducible signed release yet. All M3 checklist items remain open until the complete operator-facing acceptance criteria are met.

Acceptance: operators can verify builds, inspect every measurement, revoke a node and delete contributions.

## M4 — Multi-vantage investigations
- [ ] Compare DNS answers across independent nodes
- [ ] Compare TLS and HTTP reachability without collecting page contents
- [ ] Detect route and reachability divergence using public BGP data
- [ ] Separate local, resolver, transit and destination failures where evidence allows

Acceptance: no outage or censorship claim from a single vantage point or one failed request.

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
