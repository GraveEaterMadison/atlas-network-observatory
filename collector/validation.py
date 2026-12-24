"""Structural and cryptographic validation for published ATLAS snapshots."""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime
from pathlib import Path


SCHEMA = "1.0.0"


def _timestamp(value, label):
    if not isinstance(value, str):
        raise ValueError(f"{label} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{label} is not a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{label} must include a timezone")
    return parsed


def validate_freshness(snapshot, max_age_hours=18, now=None):
    """Reject snapshots older than the operational freshness budget."""
    if isinstance(max_age_hours, bool) or not isinstance(max_age_hours, (int, float)) or max_age_hours <= 0:
        raise ValueError("max_age_hours must be a positive number")
    current = now or datetime.now().astimezone()
    if current.tzinfo is None:
        raise ValueError("now must include a timezone")
    generated = _timestamp(snapshot.get("generated_at"), "generated_at")
    age_hours = (current - generated).total_seconds() / 3600
    if age_hours > max_age_hours:
        raise ValueError(f"Snapshot is stale: {age_hours:.1f} hours old (limit {max_age_hours:g})")
    if age_hours < -1:
        raise ValueError(f"Snapshot timestamp is in the future: {age_hours:.1f} hours")
    return age_hours


def validate_snapshot(snapshot):
    """Raise ValueError unless the snapshot is internally consistent and sealed."""
    if not isinstance(snapshot, dict):
        raise ValueError("Snapshot root must be a JSON object")
    if snapshot.get("schema_version") != SCHEMA:
        raise ValueError(f"Unsupported schema version: {snapshot.get('schema_version')!r}")

    expected_digest = snapshot.get("sha256")
    if not isinstance(expected_digest, str) or len(expected_digest) != 64:
        raise ValueError("Snapshot SHA-256 digest is missing or malformed")
    core = {key: value for key, value in snapshot.items() if key != "sha256"}
    canonical = json.dumps(
        core, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    actual_digest = hashlib.sha256(canonical).hexdigest()
    if actual_digest != expected_digest:
        raise ValueError("Snapshot digest mismatch")

    _timestamp(snapshot.get("generated_at"), "generated_at")
    sources = snapshot.get("sources")
    if not isinstance(sources, dict):
        raise ValueError("sources must be an object")
    atlas = sources.get("ripe_atlas", {})
    stat = sources.get("ripestat", {})
    _timestamp(atlas.get("collected_at"), "sources.ripe_atlas.collected_at")
    _timestamp(stat.get("collected_at"), "sources.ripestat.collected_at")
    if not isinstance(atlas.get("pages_read"), int) or atlas["pages_read"] < 1:
        raise ValueError("RIPE Atlas pages_read must be a positive integer")

    probes = snapshot.get("probes")
    asns = snapshot.get("asns")
    summary = snapshot.get("summary")
    quality = snapshot.get("quality")
    if not isinstance(probes, list) or not probes:
        raise ValueError("Snapshot must contain probe records")
    if not isinstance(asns, list) or not asns:
        raise ValueError("Snapshot must contain RIPEstat ASN records")
    if not isinstance(summary, dict) or not isinstance(quality, dict):
        raise ValueError("summary and quality must be objects")
    # Accept the pre-validator release as a transitional legacy snapshot. It
    # remains digest- and aggregate-checked, but its duplicate count is unknown.
    legacy_quality = (
        quality.get("pagination_complete") is None
        and quality.get("is_complete_probe_census") is True
    )
    if not legacy_quality:
        if quality.get("pagination_complete") is not True:
            raise ValueError("RIPE Atlas pagination did not complete")
        if quality.get("census_is_snapshot_consistent") is not False:
            raise ValueError("Live RIPE Atlas pagination must not claim snapshot consistency")
        duplicate_count = quality.get("duplicate_probe_records")
        if isinstance(duplicate_count, bool) or not isinstance(duplicate_count, int) or duplicate_count < 0:
            raise ValueError("duplicate_probe_records must be a non-negative integer")
    if quality.get("public_records_only") is not True:
        raise ValueError("Public-record privacy invariant failed")
    if quality.get("coordinates_are_source_obfuscated") is not True:
        raise ValueError("Coordinate provenance invariant failed")
    if quality.get("coordinate_geometry_requested") is True:
        coordinate_count = sum(
            probe.get("latitude") is not None and probe.get("longitude") is not None
            for probe in probes
        )
        minimum_coordinates = max(1, int(len(probes) * 0.05))
        if coordinate_count < minimum_coordinates:
            raise ValueError(
                "Coordinate coverage is unexpectedly low: "
                f"{coordinate_count}/{len(probes)} records have source geometry"
            )

    probe_ids = []
    country_counts = Counter()
    asn_counts = Counter()
    anchor_count = 0
    for probe in probes:
        if not isinstance(probe, dict):
            raise ValueError("Every probe record must be an object")
        probe_id = probe.get("id")
        if isinstance(probe_id, bool) or not isinstance(probe_id, int) or probe_id <= 0:
            raise ValueError("Probe IDs must be positive integers")
        probe_ids.append(probe_id)
        if probe.get("country"):
            country_counts[probe["country"]] += 1
        if probe.get("asn_v4"):
            asn_counts[probe["asn_v4"]] += 1
        if not isinstance(probe.get("is_anchor"), bool):
            raise ValueError(f"Probe {probe_id} has a non-boolean is_anchor value")
        anchor_count += int(probe["is_anchor"])
        latitude, longitude = probe.get("latitude"), probe.get("longitude")
        if (latitude is None) != (longitude is None):
            raise ValueError(f"Probe {probe_id} has only one coordinate")
        if latitude is not None:
            if not isinstance(latitude, (int, float)) or not -90 <= latitude <= 90:
                raise ValueError(f"Probe {probe_id} has an invalid latitude")
            if not isinstance(longitude, (int, float)) or not -180 <= longitude <= 180:
                raise ValueError(f"Probe {probe_id} has an invalid longitude")
    if len(probe_ids) != len(set(probe_ids)) and not legacy_quality:
        raise ValueError("Duplicate probe IDs detected")

    expected_countries = [
        {"code": code, "probes": count}
        for code, count in country_counts.most_common()
    ]
    expected_asns = [
        {"asn": int(asn), "probes": count}
        for asn, count in asn_counts.most_common(50)
    ]
    if summary.get("probe_count") != len(probes):
        raise ValueError("summary.probe_count does not match probe records")
    if summary.get("anchor_count") != anchor_count:
        raise ValueError("summary.anchor_count does not match probe records")
    if summary.get("country_count") != len(country_counts):
        raise ValueError("summary.country_count does not match probe records")
    if summary.get("countries") != expected_countries:
        raise ValueError("summary.countries does not match probe records")
    if summary.get("asns") != expected_asns:
        raise ValueError("summary.asns does not match probe records")

    asn_ids = []
    for record in asns:
        if not isinstance(record, dict):
            raise ValueError("Every RIPEstat record must be an object")
        asn = record.get("asn")
        if isinstance(asn, bool) or not isinstance(asn, int) or asn <= 0:
            raise ValueError("RIPEstat ASN identifiers must be positive integers")
        asn_ids.append(asn)
    if len(asn_ids) != len(set(asn_ids)):
        raise ValueError("Duplicate RIPEstat ASN records detected")
    if not set(asn_ids).issubset({item["asn"] for item in expected_asns}):
        raise ValueError("RIPEstat records include an ASN absent from probe summary")
    if stat.get("records") != len(asns):
        raise ValueError("RIPEstat source record count does not match records")
    if not isinstance(quality.get("ripestat_partial_errors"), list):
        raise ValueError("RIPEstat partial errors must be recorded as a list")
    probe_states = snapshot.get("probe_states")
    if probe_states is not None:
        if not isinstance(probe_states, list) or not probe_states:
            raise ValueError("probe_states must be a non-empty list when present")
        state_ids = []
        for record in probe_states:
            if not isinstance(record, dict):
                raise ValueError("Every public probe state must be an object")
            probe_id = record.get("id")
            if isinstance(probe_id, bool) or not isinstance(probe_id, int) or probe_id <= 0:
                raise ValueError("Public probe state IDs must be positive integers")
            if "status" not in record:
                raise ValueError(f"Public probe {probe_id} is missing status")
            state_ids.append(probe_id)
        if len(state_ids) != len(set(state_ids)):
            raise ValueError("Duplicate public probe state records detected")
        if quality.get("probe_state_pagination_complete") is not True:
            raise ValueError("Public probe state pagination must be explicitly complete")
        if isinstance(quality.get("probe_state_duplicate_records"), bool) or not isinstance(quality.get("probe_state_duplicate_records"), int) or quality["probe_state_duplicate_records"] < 0:
            raise ValueError("probe_state_duplicate_records must be a non-negative integer")
    routing = snapshot.get("routing")
    if routing is not None:
        if not isinstance(routing, list):
            raise ValueError("routing must be a list when present")
        routing_ids = []
        for record in routing:
            if not isinstance(record, dict):
                raise ValueError("Every routing record must be an object")
            asn = record.get("asn")
            if isinstance(asn, bool) or not isinstance(asn, int) or asn <= 0:
                raise ValueError("Routing ASN identifiers must be positive integers")
            routing_ids.append(asn)
            if not isinstance(record.get("routing_status"), dict):
                raise ValueError(f"Routing status for AS{asn} must be an object")
            prefixes = record.get("announced_prefixes")
            if not isinstance(prefixes, list) or any(not isinstance(p, str) for p in prefixes):
                raise ValueError(f"Announced prefixes for AS{asn} must be a string list")
            if len(prefixes) != len(set(prefixes)):
                raise ValueError(f"Duplicate announced prefixes for AS{asn}")
            sources_record = record.get("sources")
            if not isinstance(sources_record, dict) or not all(
                isinstance(sources_record.get(key), str) and sources_record[key].startswith("https://")
                for key in ("routing_status", "announced_prefixes")
            ):
                raise ValueError(f"Routing source URLs for AS{asn} are missing")
        if len(routing_ids) != len(set(routing_ids)):
            raise ValueError("Duplicate routing ASN records detected")
    if "ripestat_routing_partial_errors" in quality and not isinstance(quality["ripestat_routing_partial_errors"], list):
        raise ValueError("RIPEstat routing partial errors must be recorded as a list")
    return True


def validate_file(path):
    with Path(path).open(encoding="utf-8") as handle:
        snapshot = json.load(handle)
    validate_snapshot(snapshot)
    return snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", nargs="?", type=Path, default=Path("data/observatory.json"))
    parser.add_argument("--max-age-hours", type=float, help="fail when generated_at is older than this many hours")
    args = parser.parse_args()
    snapshot = validate_file(args.snapshot)
    if args.max_age_hours is not None:
        age = validate_freshness(snapshot, args.max_age_hours)
        print(f"Snapshot freshness: {age:.1f} hours (limit {args.max_age_hours:g})")
    prefix = "Legacy snapshot valid (refresh required): " if snapshot.get("quality", {}).get("is_complete_probe_census") is True else "Snapshot valid: "
    print(
        prefix
        + f"{snapshot['summary']['probe_count']} probes, "
        + f"{snapshot['summary']['country_count']} countries, "
        + f"SHA-256 {snapshot['sha256']}"
    )


if __name__ == "__main__":
    main()
