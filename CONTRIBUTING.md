# Contributing to ATLAS

ATLAS is an evidence-first public infrastructure project. Contributions should improve measurement quality, reproducibility, security or accessibility—not add decorative complexity.

## Before opening a pull request

1. Search existing issues and pull requests.
2. Describe the user or research problem being solved.
3. Identify the upstream source and its terms.
4. State what can be observed, what is inferred and what remains unknown.
5. Include tests for parsing, aggregation and failure cases.

## Local checks

```bash
python -m unittest discover -s tests -v
python -m compileall -q collector tests
node --check web/app.js
```

## Data correctness rules

- Never replace a valid snapshot with an empty, truncated or partial probe census.
- Keep upstream source URLs and collection timestamps.
- Preserve source-provided coordinate obfuscation.
- Do not turn missing data into zero.
- Do not infer censorship, outages or malicious behavior from one failed observation.
- Keep derived metrics reproducible from raw source records and documented transformations.
- Do not collect private measurements or host-identifying information.

## Community nodes

Node agents are not accepted in the current release. A future node contribution must wait for a published threat model, opt-in consent flow, signed report format, revocation design, network egress controls and privacy review.

## Pull request expectations

- Keep changes focused.
- Explain compatibility and migration impact.
- Update the data dictionary and roadmap when schemas change.
- Ensure CI and security checks pass.
- Avoid automatic dependency upgrades that alter data semantics without review.
