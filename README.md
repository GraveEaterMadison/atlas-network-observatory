# ATLAS — Open Network Observatory

**Public website:** https://graveeatermadison.github.io/atlas-network-observatory/

ATLAS is an evidence-first public observatory for Internet infrastructure. It turns public RIPE Atlas probe metadata and RIPEstat routing intelligence into reproducible, timestamped, downloadable observations.

**This first release is a public-data observatory.** It does not claim to measure every ISP, detect censorship, or provide a live global view. RIPE Atlas probe coordinates are privacy-obfuscated by RIPE NCC; ATLAS preserves that limitation and never attempts to reverse it.

## Current capabilities
- Collect public, connected RIPE Atlas probe metadata with bounded pagination and deduplicate repeated probe IDs.
- Validate snapshot digests, record uniqueness, aggregate counts, coordinate bounds and provenance before publication.
- Collect RIPEstat ASN overview records for the most represented ASNs.
- Normalize records, compute a SHA-256 digest and write a versioned JSON snapshot.
- Publish a responsive static website with coverage, ASN and provenance views.
- Explore public probe records with country / ID / ASN filters and export the filtered result as CSV.
- Verify snapshot structure and source-quality flags in CI and before publication.
- Run scheduled collection, CI, security checks and dependency updates.

## Architecture
RIPE Atlas public REST API + RIPEstat Data API → collector → validation → versioned JSON snapshots → static site / GitHub Pages.

GitHub Actions orchestrates ingestion and publication; it is not the measurement plane. Community-operated nodes and active measurements are future phases requiring explicit opt-in, secure identity, abuse controls and operational funding. This repository does not launch active probes.

## Run locally
Python 3.11+; runtime collector uses only the standard library.

```bash
python -m collector.pipeline --output data
python -m unittest discover -s tests -v
python -m http.server 8000 --directory web
```

## Data sources
- [RIPE Atlas API](https://atlas.ripe.net/docs/apis/): public probe metadata.
- [RIPEstat Data API](https://stat.ripe.net/docs/data-api/ripestat-data-api): public ASN metadata.

ATLAS is independent and is not affiliated with RIPE NCC. Public read-only endpoints are used; no API keys are required.

## Privacy and integrity
1. Only public upstream records are collected.
2. No probe host names, personal data or private measurement results are requested.
3. Coordinates remain exactly as supplied by RIPE Atlas (already obfuscated).
4. Probe IDs repeated across live API pages are deduplicated; the duplicate count is recorded.
5. Pagination is completed, but the upstream API is not snapshot-isolated. ATLAS therefore does not claim that all pages represent one perfectly consistent instant.
6. Each snapshot includes schema version, source timestamps and a SHA-256 digest.
7. Failed or invalid collection never overwrites the last known-good snapshot.
8. Historical snapshots are bounded to keep the repository practical.

## Continuous maintenance schedule
- **Every 6 hours:** refresh public probe and ASN datasets.
- **Every push / pull request:** unit tests, Python compilation and website checks.
- **Daily:** validate snapshot freshness and integrity.
- **Weekly:** CodeQL and dependency security audit.
- **Weekly:** Dependabot PRs for Python and GitHub Actions.

Scheduled GitHub workflows can be delayed under platform load. ATLAS records actual collection times rather than promising exact execution times.

## Upgrade policy
ATLAS upgrades safely, not blindly: dependency changes arrive as PRs, tests must pass, data refreshes are validated, and privacy or measurement-protocol changes require reviewed pull requests.

See [ROADMAP.md](ROADMAP.md) for phased development.

## License
MIT. Upstream datasets remain subject to their source terms and attribution requirements.
