# RIPEstat response handling

ATLAS consumes the RIPEstat Data API through its common JSON response envelope.
A successful HTTP response alone is not sufficient: RIPEstat can report
application-level failures in the JSON body.

The collector therefore checks, when supplied:

- `status` must be `ok`;
- `status_code` must be a 2xx integer (booleans are not integers here);
- `data_call_status` must be `supported` or a version-qualified supported value such as `supported - based on 2.1`;
- `data` must be a JSON object.

Calls marked `deprecated`, `development` or `unsupported` are not ingested. The collector also accepts RIPEstat's observed version-qualified supported form (`supported - based on <major>.<minor>`), while rejecting malformed suffixes and other lifecycle states.
This avoids publishing an error-shaped empty result as valid network intelligence.
Older cached fixtures that predate optional envelope metadata remain accepted,
provided they contain an object-valued `data` field.

For ASN overview records ATLAS preserves the endpoint name, lifecycle status,
response version and cache indicator when present. Routing and announced-prefix
records preserve their response versions. These fields help trace changes in
upstream behaviour; they are not claims that cached data is real-time.

RIPEstat documents the envelope and its lifecycle values at
https://stat.ripe.net/docs/data-api/ripestat-data-api. Endpoint metadata can be
queried at `/data/<endpoint>/meta`; maintainers should review endpoint lifecycle
and version information when changing ingestion behaviour.

No probe identities beyond public probe IDs already returned in public result
records are inferred, and this change does not create or modify RIPE Atlas
measurements.

## Complete upstream failures and CI diagnostics

The collector records partial per-ASN failures when at least one ASN overview
request succeeds. If every selected request fails, it aborts the refresh so the
last-known-good snapshot is not replaced by incomplete data. The raised error
now includes up to five bounded per-ASN failure messages and a count of any
additional failures. This makes scheduled workflow logs actionable without
dumping full upstream response bodies or collecting additional probe data.

RIPEstat documents application-level response status, endpoint lifecycle
metadata and cache behaviour in its
[Data API reference](https://stat.ripe.net/docs/data-api/ripestat-data-api).
A failed refresh should be investigated at the upstream/API layer; it must not
be worked around by publishing an empty or partial ASN dataset.
