# Cloudflare Workers + D1 deployment target

This is the initial Cloudflare hosting scaffold for the ATLAS community registry. It creates a Worker health endpoint and a D1 schema, but deliberately keeps all `/v1/*` registry operations disabled.

## Why registry operations are disabled

The existing Python protocol signs canonical JSON using Python's JSON number formatting. JavaScript `JSON.parse` and `JSON.stringify` can normalize numeric values differently (for example, `10.0` versus `10`). Enabling report verification before cross-language fixtures prove byte-for-byte canonicalization parity could reject legitimate reports or undermine signature verification. The Worker therefore fails closed until that compatibility work and security tests are complete.

## Cloudflare setup

1. Create a D1 database named `atlas-community-registry` in the Cloudflare dashboard.
2. Copy its database ID into `wrangler.jsonc`, replacing `REPLACE_WITH_D1_DATABASE_ID`.
3. Apply `migrations/0001_registry.sql` to that D1 database.
4. Connect this repository to Cloudflare Workers & Pages using the Cloudflare GitHub App.
5. Configure the project to use the repository root, no build command, and `npx wrangler deploy` as the deploy command.
6. Deploy. The health endpoint is `/health` on the assigned `workers.dev` hostname.

No paid domain or VPS is required. Do not enable public enrollment or send real node reports while `/v1/*` returns 503.

## Local checks

Run `npm install`, `npm run check`, and `npm test`. Deployment should be considered a hosting smoke test only, not approval for public enrollment.

## Free-tier operations

Cloudflare Workers and D1 have finite free quotas. D1 operations can fail when daily quotas are exhausted. Monitor usage and do not promise uninterrupted service or unlimited retention on a free plan.
