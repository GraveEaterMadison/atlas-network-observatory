"""Reproducible temporal comparisons for ATLAS source snapshots."""
from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import datetime, timezone


def _canonical_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def _status(probe):
    value = probe.get("status")
    if isinstance(value, dict):
        return value.get("id", value.get("name"))
    return value


def _event(kind, subject, change, previous, current, confidence, coverage, explanation):
    payload = {
        "event_type": kind,
        "subject": subject,
        "change": change,
        "observed_at": current.get("generated_at"),
        "previous_observed_at": previous.get("generated_at"),
        "source_snapshots": {
            "previous": previous["_archive_path"],
            "current": current["_archive_path"],
        },
        "source_digests": {
            "previous": previous.get("sha256"),
            "current": current.get("sha256"),
        },
        "confidence": confidence,
        "coverage": coverage,
        "explanation": explanation,
    }
    payload["event_id"] = _canonical_digest(payload)
    return payload


def snapshot_release_url(generated_at, digest):
    """Return the immutable GitHub Release asset URL for a snapshot archive."""
    observed = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
    if observed.tzinfo is None:
        raise ValueError("snapshot generated_at must include a timezone")
    day = observed.astimezone(timezone.utc).strftime("%Y%m%d")
    tag = f"atlas-snapshots-{day}"
    return (
        "https://github.com/GraveEaterMadison/atlas-network-observatory/"
        f"releases/download/{tag}/{digest}.json.gz"
    )


def update_delta_release_urls(delta):
    """Rewrite snapshot references in a delta to their immutable release assets."""
    urls = {}
    for key in ("previous_snapshot", "current_snapshot"):
        snapshot = delta.get(key) or {}
        digest, generated_at = snapshot.get("sha256"), snapshot.get("generated_at")
        if isinstance(digest, str) and isinstance(generated_at, str):
            url = snapshot_release_url(generated_at, digest)
            snapshot["path"] = url
            urls["previous" if key == "previous_snapshot" else "current"] = url
    for event in delta.get("events", []):
        sources = event.get("source_snapshots")
        if isinstance(sources, dict):
            for side, url in urls.items():
                sources[side] = url
    return delta


def build_delta(previous, current, previous_archive, current_archive):
    """Compare two sealed snapshots; never interpret missing records as outages."""
    old = dict(previous)
    new = dict(current)
    old["_archive_path"] = previous_archive
    new["_archive_path"] = current_archive
    probe_state_baseline = isinstance(old.get("probe_states"), list) and isinstance(new.get("probe_states"), list)
    if probe_state_baseline:
        old_probe_source, new_probe_source = old["probe_states"], new["probe_states"]
    else:
        # Compare like-for-like connected-probe censuses across the schema transition.
        old_probe_source, new_probe_source = old.get("probes", []), new.get("probes", [])
    old_probes = {int(p["id"]): p for p in old_probe_source}
    new_probes = {int(p["id"]): p for p in new_probe_source}
    old_at = old.get("generated_at")
    new_at = new.get("generated_at")
    events = []

    coverage = {
        "previous_public_probe_records": len(old_probes),
        "current_public_probe_records": len(new_probes),
        "previous_pagination_complete": old.get("quality", {}).get("pagination_complete") is True,
        "current_pagination_complete": new.get("quality", {}).get("pagination_complete") is True,
        "census_snapshot_isolated": False,
        "matched_probe_records": len(old_probes.keys() & new_probes.keys()),
    }
    if ("probe_states" in old) != ("probe_states" in new):
        events.append(_event("observation_gap", {"type": "source", "id": "probe-state-baseline"},
            {"kind": "probe_state_baseline_transition"}, old, new, "low", coverage,
            "One snapshot predates the all-public probe-state series; connected-probe records are compared to preserve like-for-like coverage."))
    for probe_id in sorted(old_probes.keys() | new_probes.keys()):
        before, after = old_probes.get(probe_id), new_probes.get(probe_id)
        subject = {"type": "probe", "id": probe_id, "url": f"https://atlas.ripe.net/probes/{probe_id}/"}
        if before is None:
            events.append(_event("source_change", subject, {"kind": "probe_first_observed"}, old, new,
                                 "medium", coverage, "Probe appears in the current public connected-probe census."))
            continue
        if after is None:
            events.append(_event("observation_gap", subject, {"kind": "probe_absent_from_current_census"},
                                 old, new, "low", coverage,
                                 "Probe was present previously but is absent now; this is not proof that it went offline."))
            continue
        changes = {}
        for field in ("country", "asn_v4", "asn_v6"):
            if before.get(field) != after.get(field):
                changes[field] = {"from": before.get(field), "to": after.get(field)}
        if _status(before) != _status(after):
            changes["status"] = {"from": _status(before), "to": _status(after)}
        if changes:
            events.append(_event("source_change", subject, changes, old, new, "high", coverage,
                                 "A field changed between two public RIPE Atlas source snapshots."))

    old_asns = {int(a["asn"]): a for a in old.get("asns", [])}
    new_asns = {int(a["asn"]): a for a in new.get("asns", [])}
    for asn in sorted(old_asns.keys() | new_asns.keys()):
        before, after = old_asns.get(asn), new_asns.get(asn)
        subject = {"type": "asn", "id": asn, "url": f"https://stat.ripe.net/AS{asn}"}
        if before is None or after is None:
            events.append(_event("observation_gap", subject, {"kind": "asn_record_missing",
                                 "side": "previous" if before is None else "current"}, old, new, "low",
                                 {"previous_asn_records": len(old_asns), "current_asn_records": len(new_asns)},
                                 "RIPEstat ASN overview coverage differs between snapshots."))
        elif (before.get("holder"), before.get("announced")) != (after.get("holder"), after.get("announced")):
            events.append(_event("source_change", subject, {
                "holder": {"from": before.get("holder"), "to": after.get("holder")},
                "announced": {"from": before.get("announced"), "to": after.get("announced")},
            }, old, new, "high", {"previous_asn_records": len(old_asns), "current_asn_records": len(new_asns)},
                "RIPEstat ASN overview fields changed."))

    routing_baseline = isinstance(old.get("routing"), list) and isinstance(new.get("routing"), list)
    old_routing = {int(x["asn"]): x for x in old.get("routing", [])} if routing_baseline else {}
    new_routing = {int(x["asn"]): x for x in new.get("routing", [])} if routing_baseline else {}
    if not routing_baseline:
        events.append(_event("observation_gap", {"type": "source", "id": "ripestat-routing-baseline"},
            {"kind": "routing_baseline_not_available"}, old, new, "low",
            {"previous_routing_baseline": isinstance(old.get("routing"), list),
             "current_routing_baseline": isinstance(new.get("routing"), list)},
            "The routing time series is being initialized; no prefix withdrawal or routing change is inferred from the missing baseline."))
    for asn in sorted(old_routing.keys() | new_routing.keys()):
        before, after = old_routing.get(asn), new_routing.get(asn)
        subject = {"type": "asn", "id": asn, "url": f"https://stat.ripe.net/AS{asn}"}
        if before is None or after is None:
            events.append(_event("observation_gap", subject, {"kind": "routing_observation_missing"}, old, new,
                                 "low", {"previous_routing_asns": len(old_routing), "current_routing_asns": len(new_routing)},
                                 "Routing observation is missing on one side; no routing withdrawal is inferred."))
            continue
        before_prefixes = set(before.get("announced_prefixes", []))
        after_prefixes = set(after.get("announced_prefixes", []))
        if before_prefixes != after_prefixes:
            events.append(_event("source_change", subject, {
                "kind": "announced_prefix_set_changed",
                "added_prefixes": sorted(after_prefixes - before_prefixes),
                "removed_prefixes": sorted(before_prefixes - after_prefixes),
            }, old, new, "medium", {
                "previous_prefix_count": len(before_prefixes), "current_prefix_count": len(after_prefixes),
                "min_peers_seeing": 10, "window": "RIPEstat default recent window",
            }, "RIPEstat announced-prefixes results differ; default peer visibility filtering applies."))
        before_status = before.get("routing_status") or {}
        after_status = after.get("routing_status") or {}
        comparable = ("visibility", "announced_space", "observed_neighbours")
        before_view = {key: before_status.get(key) for key in comparable}
        after_view = {key: after_status.get(key) for key in comparable}
        if before_view != after_view:
            events.append(_event("source_change", subject, {
                "kind": "routing_status_changed", "from": before_view, "to": after_view,
            }, old, new, "medium", {"previous_routing_observation": True, "current_routing_observation": True},
                "RIPEstat routing visibility or announced-space fields changed between collection times."))

    # A large count swing is a review signal, not an outage or attribution claim.
    old_count, new_count = len(old.get("probes", [])), len(new.get("probes", []))
    if old_count and abs(new_count - old_count) / old_count >= 0.20:
        events.append(_event("inferred_anomaly", {"type": "probe_census", "id": "public-connected-probes"},
            {"kind": "large_census_change", "from": old_count, "to": new_count,
             "relative_change": round((new_count - old_count) / old_count, 4)},
            old, new, "low", coverage,
            "A census-size change of at least 20% merits review. Pagination is live and not snapshot-isolated; this is not evidence of an outage."))

    events.sort(key=lambda item: (item["observed_at"] or "", item["event_type"], item["event_id"]))
    return {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "previous_snapshot": {"path": previous_archive, "sha256": previous.get("sha256"), "generated_at": old_at},
        "current_snapshot": {"path": current_archive, "sha256": current.get("sha256"), "generated_at": new_at},
        "event_count": len(events),
        "events": events,
        "methodology": "Exact comparison of archived source snapshots; missing records are observation gaps, never automatic outage claims.",
    }


def flatten_events(deltas):
    for delta in deltas:
        for event in delta.get("events", []):
            yield event


def events_csv(events):
    columns = ["event_id", "observed_at", "event_type", "subject_type", "subject_id",
               "confidence", "change", "source_previous", "source_current", "explanation"]
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    for event in events:
        subject = event.get("subject", {})
        writer.writerow({
            "event_id": event.get("event_id"), "observed_at": event.get("observed_at"),
            "event_type": event.get("event_type"), "subject_type": subject.get("type"),
            "subject_id": subject.get("id"), "confidence": event.get("confidence"),
            "change": json.dumps(event.get("change", {}), sort_keys=True),
            "source_previous": event.get("source_snapshots", {}).get("previous"),
            "source_current": event.get("source_snapshots", {}).get("current"),
            "explanation": event.get("explanation"),
        })
    return output.getvalue()
