# ATLAS — Open Network Observatory

**Public website:** https://graveeatermadison.github.io/atlas-network-observatory/

ATLAS is an evidence-first public observatory for Internet infrastructure. It turns public RIPE Atlas probe metadata and RIPEstat routing intelligence into reproducible, timestamped, downloadable observations.

**This first release is a public-data observatory.** It does not claim to measure every ISP, detect censorship, or provide a live global view. RIPE Atlas probe coordinates are privacy-obfuscated by RIPE NCC; ATLAS preserves that limitation and never attempts to reverse it.

## Current capabilities
- Collect public, connected RIPE Atlas probe metadata with bounded pagination and deduplicate repeated probe IDs.
- Validate snapshot digests, record uniqueness, aggregate counts, coordinate bounds and provenance before publication.
- Collect RIPEstat ASN overview, BGP routing-status and announced-prefix snapshots for the most represented ASNs.
- Archive compressed, digest-addressed raw snapshots and generate event deltas with links to both source snapshots.
- Distinguish source changes, observation gaps and low-confidence inferred census anomalies; every event includes confidence and coverage metadata.
- Publish a historical JSON event feed and CSV export; query the retained event archive locally by time, event type, country, ASN or probe ID.
- Catalogue public RIPE Atlas measurements and publish reproducible ping latency / packet-loss summaries with exact windows, observed probe IDs and transformation versions. RIPE Atlas RTT values are already in milliseconds and are preserved as supplied.
- Normalize records, compute a SHA-256 digest and write a versioned JSON snapshot.
- Publish a responsive static website with coverage, ASN and provenance views.
- Explore public probe records with country / ID / ASN filters and export the filtered result as CSV.
- Verify snapshot structure and source-quality flags in CI and before publication.
- Provide opt-in, local-only Ed25519 node identity and signed-report protocol primitives; live community enrollment and report ingestion remain disabled.

## Architecture
RIPE Atlas public REST API + RIPEstat Data API → collector → validation → compressed immutable snapshots → temporal event engine → JSON/CSV historical API → static site / GitHub Pages.

GitHub Actions orchestrates ingestion and publication; it is not the measurement plane. The community-node protocol is currently a local signing/verifying foundation only: it does not install a daemon, run measurements, open a listener, enroll a node, or upload reports.

## Community-node protocol preview (not live enrollment)

The M3 foundation defines bounded, canonical JSON reports signed with Ed25519, public-key fingerprints, old-key-authorized credential rotation proofs, expiry checks and verifier-side revocation checks. The local helper is opt-in and performs no network activity.

    python -m pip install -r requirements.txt
    python -m community.agent keygen --private-key node-private.pem --public-key node-public.pem
    python -m community.agent sign-report --private-key node-private.pem --input report.json --output report.signed.json

The report input must follow the strict schema in community/protocol.py and use opaque pre-registered target identifiers. Keep the private key secret. A signed report is only a local artifact; there is currently no enrollment, upload or ingestion endpoint. Read the community-node threat model at docs/COMMUNITY_NODE_THREAT_MODEL.md before experimenting. Do not run a node on a production network or submit real telemetry until the remaining M3 controls are implemented and reviewed.

## Run locally
Python 3.11+; the existing collector uses the standard library. The community protocol additionally requires the cryptography package listed in requirements.txt.

    python -m collector.pipeline --output data
    python -m collector.api --data data --since 2026-12-01T00:00:00+00:00 --format json
    python -m collector.api --data data --type source_change --format csv
    python -m collector.measurements --output data/measurements
    python -m unittest discover -s tests -v
    python -m http.server 8000 --directory web

## Data sources
- [RIPE Atlas API](https://atlas.ripe.net/docs/apis/): public probe metadata.
- [RIPEstat Data API](https://stat.ripe.net/docs/data-api/ripestat-data-api): public ASN metadata.
- [RIPE Atlas measurement API](https://atlas.ripe.net/docs/apis/rest-api-reference/measurements/): public measurement metadata and result records.

ATLAS is independent and is not affiliated with RIPE NCC. Public read-only endpoints are used; no API keys are required.

## Privacy and integrity
1. Only public upstream records are collected.
2. No probe host names, personal data or private measurement results are requested.
3. Coordinates remain exactly as supplied by RIPE Atlas (already obfuscated).
4. Probe IDs repeated across live API pages are deduplicated; the duplicate count is recorded.
5. Pagination is completed, but the upstream API is not snapshot-isolated. ATLAS therefore does not claim that all pages represent one perfectly consistent instant.
6. Each snapshot includes schema version, source timestamps and a SHA-256 digest.
7. Failed or invalid collection never overwrites the last known-good snapshot.
8. Temporal archives retain the most recent 180 deltas and the raw snapshots required to reproduce those deltas. Snapshot files are gzip-compressed and addressed by their SHA-256 digest.
9. RIPEstat announced-prefix results use the documented default visibility threshold (10 RIS peers); low-visibility announcements may be omitted.
10. A probe missing from a later connected-probe census is an observation gap, not proof of an outage. Census-size anomalies are review signals only.
11. Measurement summaries use public ping results from a fixed 24-hour window. Each summary records observed probe IDs, result and packet counts, source measurement URL, window bounds and transformation version. Other public measurement types are catalogued but not misrepresented as latency tests.
12. Measurement collection is read-only: ATLAS does not create, update or stop measurements. A result response exceeding 12 MiB is omitted and reported as a per-measurement error.
13. Community-node reports reject unknown fields, raw target names, URLs and payloads; only bounded measurement summaries with opaque target identifiers are permitted. The current helper does not transmit data.

## Continuous maintenance schedule
- **Every 6 hours:** refresh public probe and ASN datasets.
- **Every push / pull request:** unit tests, Python compilation and website checks.
- **Daily:** validate snapshot freshness and integrity.
- **Weekly:** CodeQL and dependency security audit.
- **Weekly:** Dependabot PRs for Python and GitHub Actions.

Scheduled GitHub workflows can be delayed under platform load. ATLAS records actual collection times rather than promising exact execution times.

## Upgrade policy
ATLAS upgrades safely, not blindly: dependency changes arrive as PRs, tests must pass, data refreshes are validated, and privacy or measurement-protocol changes require reviewed pull requests.

See ROADMAP.md for phased development.

## License
MIT. Upstream datasets remain subject to their source terms and attribution requirements.
