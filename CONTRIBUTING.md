# Contributing to ATLAS

ATLAS is an evidence-first public infrastructure project. Contributions should improve measurement quality, reproducibility, security or accessibility—not add decorative complexity.

## Before opening a pull request

1. Search existing issues and pull requests.
2. Describe the user or research problem being solved.
3. Identify the upstream source and its terms.
4. State what can be observed, what is inferred and what remains unknown.
5. Include tests for parsing, aggregation and failure cases.

## Local checks

    python -m pip install -r requirements.txt
    python -m unittest discover -s tests -v
    python -m compileall -q collector community tests
    node --check web/app.js

## Data correctness rules

- Never replace a valid snapshot with an empty, truncated or partial probe census.
- Keep upstream source URLs and collection timestamps.
- Preserve source-provided coordinate obfuscation.
- Do not turn missing data into zero.
- Do not infer censorship, outages or malicious behavior from one failed observation.
- Keep derived metrics reproducible from raw source records and documented transformations.
- Do not collect private measurements or host-identifying information.

## Community nodes

The M3 branch contains an implementation preview: local Ed25519 key generation and report signing, a transactional SQLite registry, signed report verification, duplicate detection, credential rotation, revocation publication, operator-gated contribution deletion and basic rate limits.

The registry does not run probes or execute contributor code. Its report schema excludes browsing history, URLs, DNS query names, page contents, request bodies, cookies, credentials and user payloads. It stores signed aggregate reports and minimal lifecycle audit events. Contribution deletion removes stored report JSON but retains minimal audit metadata; backup expiry is an operator responsibility.

**Community enrollment is not open.** Do not deploy the service publicly or submit real telemetry until the deployment guide's TLS, firewall, secrets, backups, abuse response, independent security/privacy review and staging acceptance gates are completed. See docs/COMMUNITY_NODE_THREAT_MODEL.md and docs/COMMUNITY_REGISTRY_OPERATIONS.md.

## Pull request expectations

- Keep changes focused.
- Explain compatibility and migration impact.
- Update the data dictionary and roadmap when schemas change.
- Ensure CI and security checks pass.
- Avoid automatic dependency upgrades that alter data semantics without review.
