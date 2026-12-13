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
- Publish historical JSON/CSV event feeds and query retained event archives locally.
- Catalogue public RIPE Atlas measurements and publish reproducible ping latency/loss summaries with exact windows, observed probe IDs and transformation versions.
- Provide a responsive static website with coverage, ASN, measurement and provenance views.
- Provide a community registry preview with signed reports, operator-gated enrollment, persistent duplicate detection, key rotation, revocation publication, contribution deletion and SQLite-backed throttles. This service is not yet approved for public enrollment.

## Architecture
RIPE Atlas public REST API + RIPEstat Data API → collector → validation → compressed immutable snapshots → temporal event engine → JSON/CSV historical API → static site / GitHub Pages.

The community registry is a separate WSGI service and is not deployed by GitHub Pages. It does not execute probes or collect end-user traffic. See [the operations guide](docs/COMMUNITY_REGISTRY_OPERATIONS.md), [the threat model](docs/COMMUNITY_NODE_THREAT_MODEL.md), and the example [systemd](deploy/atlas-registry.service) / [Nginx](deploy/nginx-atlas-registry.conf) deployment files. These templates still require host-specific configuration and validation.

## Community registry preview — not open for enrollment

The local helper generates Ed25519 keys and signs prepared privacy-minimal reports. The registry service can verify reports, prevent duplicate submissions, rotate credentials using old-key proofs, issue short-lived single-use enrollment invitations, publish revocations, and delete stored report contributions.

For local key creation and report signing:

    python -m pip install -r requirements.txt
    python -m community.agent keygen --private-key node-private.pem --public-key node-public.pem
    python -m community.agent sign-report --private-key node-private.pem --input report.json --output report.signed.json

Never share the private key. The service is not a public launch: it requires a separately provisioned host, TLS reverse proxy, persistent protected database, secret management, monitoring, backups, abuse response and independent security/privacy review. Do not invite nodes or send real telemetry until the operational launch gates in the operations guide are completed.

## Run locally
Python 3.12+ is used by CI. Install requirements for the community protocol and registry.

    python -m pip install -r requirements.txt
    python -m collector.pipeline --output data
    python -m collector.api --data data --since 2026-12-01T00:00:00+00:00 --format json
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
4. Failed or invalid collection never overwrites the last known-good snapshot.
5. Measurement collection is read-only; ATLAS does not create, update or stop measurements.
6. Community reports accept only bounded aggregate values and opaque target identifiers. URLs, hostnames, DNS query names, browsing history, page contents, request bodies, cookies and credentials are not report fields.
7. The registry does not persist client IP addresses. Lifecycle audit metadata retains opaque node IDs and event timestamps after contribution deletion; backup expiry must be governed operationally.

## Continuous maintenance schedule
- **Every 6 hours:** refresh public probe and ASN datasets.
- **Every push / pull request:** unit tests, Python compilation and website checks.
- **Daily:** validate snapshot freshness and integrity.
- **Weekly:** CodeQL and dependency security audit.
- **Weekly:** Dependabot PRs for Python and GitHub Actions.

See [ROADMAP.md](ROADMAP.md) for phased development.

## License
MIT. Upstream datasets remain subject to their source terms and attribution requirements.
