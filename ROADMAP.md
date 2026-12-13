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
- [ ] Catalogue existing public RIPE Atlas measurements
- [ ] Measurement metadata and methodology registry
- [ ] Latency/loss summaries with sample counts and explicit time windows
- [ ] No new measurements until credits, permissions and abuse controls are reviewed

Acceptance: every chart links to a public measurement ID, probe set, query window and transformation version.

## M3 — Community node protocol
- [ ] Explicit opt-in node agent
- [ ] Signed reports, rotating credentials and revocation
- [ ] Minimal telemetry; no browsing history or user payload capture
- [ ] Rate limits, egress safeguards and abuse reporting
- [ ] Reproducible builds and published threat model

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
