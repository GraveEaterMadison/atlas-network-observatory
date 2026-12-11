# ATLAS continuous operations and upgrade schedule

All times are UTC. GitHub Actions scheduled jobs are best-effort and may start late during platform load; every run records actual timestamps.

| Cadence | Workflow / mechanism | Work | Safety boundary |
|---|---|---|---|
| Every 6 hours at :17 | `refresh-data.yml` | Refresh public probe census and RIPEstat ASN metadata; validate; publish Pages | Never publish empty or incomplete probe census |
| Daily at 04:29 | `health.yml` | Recompute snapshot digest, verify schema and privacy invariants | Read-only; never edits source data |
| Every push / PR | `ci.yml` | Unit tests, Python compilation and required-site checks | PRs cannot publish production data |
| Weekly Monday at 05:41 | `security.yml` | CodeQL plus pip-audit | Findings are reviewed; no silent dependency replacement |
| Weekly | Dependabot | Propose Python and Actions dependency updates | Updates arrive as PRs and must pass CI |
| Monthly (maintainer review) | Release checklist | Review upstream API changes, roadmap, privacy, data quality and issue backlog | Breaking changes require a versioned migration and review |
| Quarterly (maintainer review) | Protocol review | Review node-agent threat model, abuse controls and retention | No community nodes until security acceptance criteria are met |

## Upgrade loop

1. Dependabot opens version-update PRs weekly.
2. CI and CodeQL run against each PR.
3. A maintainer reviews changelogs, license changes and security advisories.
4. Merge only after tests pass; pin or constrain dependencies if upstream compatibility is uncertain.
5. Scheduled refresh jobs verify that upstream data contracts still behave as expected.
6. Data snapshots are updated independently of application code. A data failure must not be treated as a reason to upgrade code blindly.
7. Monthly review selects the next roadmap milestone and records a decision in GitHub Issues.

## Why the system does not auto-merge everything

A network observatory can publish misleading conclusions if a dependency changes parsing, timestamps, field semantics or geolocation treatment. Automatic PR creation is useful; automatic approval and deployment of arbitrary dependency changes is not. ATLAS uses automation to detect and prepare upgrades, with human review for changes that can affect data correctness or privacy.

## Operational limits

- A six-hour refresh is a scheduled batch, not a live measurement feed.
- The public dataset is a RIPE Atlas / RIPEstat view, not a census of every Internet network.
- No active measurements are created by this project.
- The first public release does not include a distributed volunteer node network.
- The project must disclose gaps, source failures and partial RIPEstat lookups rather than manufacture a complete picture.
