# Security policy

ATLAS processes public network metadata and is intended to be safe for independent operators.

## Reporting a vulnerability

Do not publish an exploitable vulnerability in a public issue. Use GitHub's private vulnerability reporting feature for this repository. Include affected commit, reproduction steps, impact and any suggested mitigation. Do not include private probe data, credentials or third-party personal information.

## Scope

Security-sensitive areas include:
- collector HTTP handling and upstream response parsing;
- snapshot validation and publication;
- GitHub Actions permissions and workflow dependencies;
- future community-node identity, signing, update and revocation mechanisms.

## Current boundaries

- The current release performs read-only requests to public RIPE Atlas and RIPEstat APIs.
- It does not execute contributor-provided code.
- It does not launch active measurements.
- It does not collect probe host names or private measurements.
- Coordinates remain obfuscated as provided by RIPE NCC.

## Maintainer response

The maintainer will acknowledge reports, assess severity, coordinate a fix and publish an advisory when appropriate. Please allow time for a fix before public disclosure.
