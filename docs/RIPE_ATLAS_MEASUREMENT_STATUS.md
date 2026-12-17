# RIPE Atlas measurement status compatibility

ATLAS publishes the measurement `status` value returned by the public RIPE Atlas
REST API without translating it into a locally maintained enum. This is
intentional: new upstream status values must remain visible in the catalogue
rather than being dropped or silently mapped to a potentially misleading state.

The RIPE Atlas release notes dated 18 November 2026 announced two relevant
changes: `Denied` replaces `Archived`, and `Cancelled` is a new status.
ATLAS preserves both values as received. The catalogue does not infer why a
measurement was denied or cancelled, and it does not treat either value as
evidence of a network failure.

Ping summaries remain a separate product derived from returned public result
samples within the documented 24-hour window. An empty result set produces no
summary; it is not converted into packet loss or an outage claim.

When RIPE Atlas adds or changes statuses, maintainers should add representative
fixtures to `tests/test_measurements.py` and verify that catalogue output
preserves the exact source value. Upstream reference:
https://atlas.ripe.net/docs/releases/website_index/2026-11-18
