"""Build a reproducible, read-only registry of public RIPE Atlas measurements.

No measurement is created, modified, stopped, or charged by this module.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import statistics
import tempfile
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = "https://atlas.ripe.net/api/v2/measurements/"
UA = "ATLAS-Network-Observatory/0.1 (+https://github.com/GraveEaterMadison/atlas-network-observatory)"
TRANSFORMATION_VERSION = "1.1.0"
READABLE_VERSIONS = ("1.0.0", TRANSFORMATION_VERSION)
MIN_GROUP_PROBES = 5
MIN_SENT_SHARE = 0.8
GROUP_COLUMNS = (
    "measurement_id", "target", "window_start", "window_end", "group_type", "group",
    "probes", "probes_with_reply", "rtt_median_ms", "rtt_p95_ms", "loss_percent", "low_confidence",
)
CATALOGUE_LIMIT = 500
CATALOGUE_PAGE_SIZE = CATALOGUE_LIMIT
SUMMARY_LIMIT = 8
WINDOW_HOURS = 24
MAX_RESULT_BYTES = 12 * 1024 * 1024
# Very large measurements exceed the byte limit over a full day, so retry shorter.
FALLBACK_WINDOW_SECONDS = (WINDOW_HOURS * 3600, 3600, 900, 300)
FIELDS = ",".join((
    "type", "description", "target", "af", "status", "start_time",
    "stop_time", "interval", "probes_requested", "probes_scheduled",
    "is_public", "is_oneoff", "target_asn", "tags",
))


def fetch_json(url: str, max_bytes: int = 20 * 1024 * 1024):
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                raw = response.read(max_bytes + 1)
                if len(raw) > max_bytes:
                    raise RuntimeError(f"Response exceeded the {max_bytes}-byte safety limit")
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if (exc.code == 429 or exc.code >= 500) and attempt < 3:
                time.sleep(min(2 ** attempt, 8))
                continue
            raise RuntimeError(f"RIPE Atlas HTTP {exc.code}: {url}") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            if attempt < 3:
                time.sleep(min(2 ** attempt, 8))
                continue
            raise RuntimeError(f"RIPE Atlas request failed: {exc}") from exc
    raise RuntimeError("RIPE Atlas retries exhausted")


def fetch_catalogue(limit=CATALOGUE_LIMIT):
    """Fetch a bounded, explicitly partial set of ongoing public ping measurements."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ValueError("catalogue limit must be an integer from 1 to 500")
    query = urllib.parse.urlencode({
        "is_public": "true", "hidden": "false", "status": "2", "type": "ping",
        "page": 1, "page_size": limit, "fields": FIELDS,
        "format": "json", "sort": "-probes_scheduled",
    })
    url = BASE + "?" + query
    payload = fetch_json(url)
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise RuntimeError("Unexpected RIPE Atlas measurement catalogue response")
    records, seen = [], set()
    for item in payload["results"]:
        if not isinstance(item, dict) or item.get("is_public") is not True or item.get("type") != "ping":
            continue
        status = item.get("status")
        status_id = status.get("id") if isinstance(status, dict) else None
        status_name = status.get("name") if isinstance(status, dict) else status
        if status_id is not None and status_id != 2:
            continue
        if isinstance(status_name, str) and status_name.lower() not in ("ongoing", "running"):
            continue
        mid = item.get("id")
        if isinstance(mid, int) and not isinstance(mid, bool) and mid > 0 and mid not in seen:
            seen.add(mid)
            records.append(item)
    if not records:
        raise RuntimeError("RIPE Atlas returned no ongoing public ping measurements")
    total_count = payload.get("count")
    if isinstance(total_count, bool) or not isinstance(total_count, int) or total_count < len(records):
        total_count = None
    has_more = bool(payload.get("next")) or (total_count is not None and total_count > len(records))
    metadata = {
        "scope": "ongoing public ping measurements",
        "filters": {"is_public": True, "hidden": False, "status": 2, "type": "ping"},
        "limit": limit,
        "page_size": limit,
        "total_count": total_count,
        "has_more": has_more,
        "is_partial": True,
    }
    return records[:limit], 1, metadata


def _percentile(values, fraction):
    ordered = sorted(values)
    if not ordered:
        return None
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return round(ordered[lower], 3)
    return round(ordered[lower] * (upper - position) + ordered[upper] * (position - lower), 3)


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def _failure_kind(row, packets):
    """Name why a result carries no sent packets, from the error text RIPE Atlas reports."""
    messages = [str(p["error"]) for p in packets if isinstance(p, dict) and "error" in p]
    if row.get("error") is not None:
        messages.append(str(row["error"]))
    text = " ".join(messages).lower()
    if "dns" in text or "resol" in text or "name or service" in text or row.get("dnserr"):
        return "name resolution"
    if "unreach" in text:
        return "network unreachable"
    if "permi" in text or "not permitted" in text:
        return "not permitted"
    return "other error" if text else "no reason reported"


def _parse_result(row):
    """Return (sent, lost, rtts, failure_kind) for one result, or None if it is unusable."""
    packets = row.get("result")
    sent, received = row.get("sent"), row.get("rcvd")
    counted = (type(sent) is int and type(received) is int and 0 <= received <= sent)
    if not counted and not isinstance(packets, list):
        return None
    packets = packets if isinstance(packets, list) else []
    rtts = [float(p["rtt"]) for p in packets
            if isinstance(p, dict) and _number(p.get("rtt")) and "dup" not in p]
    if not counted:
        # Without counters only replies and timeouts are packets; errors were never sent.
        sent = len(rtts) + sum(isinstance(p, dict) and "x" in p for p in packets)
        received = len(rtts)
    if sent == 0:
        return 0, 0, [], _failure_kind(row, packets)
    return sent, sent - received, rtts, None


def summarize_groups(per_probe, probe_info, af):
    """Latency and loss by country and origin network, weighting each probe equally."""
    groups = {}
    for probe_id, record in per_probe.items():
        info = probe_info.get(probe_id)
        if not info:
            continue
        country, asn_v4, asn_v6 = info
        asn = asn_v6 if af == 6 else asn_v4
        for key in (("country", country), ("asn", asn)):
            if key[1]:
                groups.setdefault(key, []).append(record)
    rows = []
    for (group_type, group), records in sorted(groups.items(), key=lambda item: (item[0][0], str(item[0][1]))):
        if len(records) < MIN_GROUP_PROBES:
            continue
        medians = [statistics.median(r["rtts"]) for r in records if r["rtts"]]
        enough = len(medians) >= MIN_GROUP_PROBES
        rows.append({
            "group_type": group_type,
            "group": str(group),
            "probes": len(records),
            "probes_with_reply": len(medians),
            "rtt_median_ms": _percentile(medians, 0.5) if enough else None,
            "rtt_p95_ms": _percentile(medians, 0.95) if enough else None,
            "loss_percent": round(100 * statistics.fmean(r["lost"] / r["sent"] for r in records), 4),
        })
    return rows


def summarize_ping_results(measurement_id, payload, start, stop, probe_info=None, af=4):
    """Summarize raw ping results. Loss counts only packets that were actually sent."""
    if not isinstance(payload, list):
        raise ValueError("Measurement results must be a JSON array")
    rtts_ms, probes, per_probe, failures = [], set(), {}, {}
    samples = with_packets = packets_sent = packets_lost = 0
    for row in payload:
        if not isinstance(row, dict):
            continue
        probe_id = row.get("prb_id")
        valid_id = type(probe_id) is int and probe_id > 0
        if valid_id:
            probes.add(probe_id)
        parsed = _parse_result(row)
        if parsed is None:
            continue
        sent, lost, rtts, failure = parsed
        samples += 1
        if failure:
            failures[failure] = failures.get(failure, 0) + 1
            continue
        with_packets += 1
        packets_sent += sent
        packets_lost += lost
        rtts_ms.extend(rtts)
        if valid_id:
            record = per_probe.setdefault(probe_id, {"sent": 0, "lost": 0, "rtts": []})
            record["sent"] += sent
            record["lost"] += lost
            record["rtts"].extend(rtts)
    silent = sum(1 for record in per_probe.values() if record["lost"] == record["sent"])
    low_confidence = not samples or with_packets / samples < MIN_SENT_SHARE
    return {
        "measurement_id": measurement_id,
        "measurement_url": f"https://atlas.ripe.net/measurements/{measurement_id}/",
        "window_start": start.isoformat(),
        "window_end": stop.isoformat(),
        "transformation_version": TRANSFORMATION_VERSION,
        "probe_ids": sorted(probes),
        "probe_count": len(probes),
        "result_sample_count": samples,
        "results_with_packets": with_packets,
        "results_without_packets": samples - with_packets,
        "send_failures": failures,
        "low_confidence": low_confidence,
        "probes_sending": len(per_probe),
        "probes_without_reply": silent,
        "packets_sent": packets_sent,
        "packets_lost": packets_lost,
        "packet_loss_percent": round(100.0 * packets_lost / packets_sent, 4) if packets_sent else None,
        "rtt_unit": "ms",
        "rtt_sample_count": len(rtts_ms),
        "rtt_min_ms": round(min(rtts_ms), 3) if rtts_ms else None,
        "rtt_mean_ms": round(statistics.fmean(rtts_ms), 3) if rtts_ms else None,
        "rtt_median_ms": _percentile(rtts_ms, 0.5),
        "rtt_p95_ms": _percentile(rtts_ms, 0.95),
        "rtt_max_ms": round(max(rtts_ms), 3) if rtts_ms else None,
        "groups": summarize_groups(per_probe, probe_info or {}, af),
        "source_url": f"{BASE}{measurement_id}/results/?start={int(start.timestamp())}&stop={int(stop.timestamp())}&public_only=true",
    }


def load_probe_info(snapshot_path):
    """Map probe ID to (country, IPv4 ASN, IPv6 ASN) from the current snapshot."""
    path = Path(snapshot_path)
    if not path.is_file():
        return {}
    probes = json.loads(path.read_text(encoding="utf-8")).get("probes") or []
    return {p["id"]: (p.get("country"), p.get("asn_v4"), p.get("asn_v6")) for p in probes}


def build_registry(now=None, catalogue=None, result_fetcher=None, probe_info=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    stop = now.astimezone(timezone.utc).replace(microsecond=0)
    if catalogue is None:
        catalogue, pages, catalogue_meta = fetch_catalogue()
    else:
        pages = 1
        catalogue_meta = {
            "scope": "provided catalogue fixture",
            "filters": {},
            "limit": len(catalogue),
            "page_size": len(catalogue),
            "total_count": len(catalogue),
            "has_more": False,
            "is_partial": False,
        }
    public = [item for item in catalogue if isinstance(item, dict) and item.get("is_public") is True]
    public.sort(key=lambda item: (
        int(item.get("probes_scheduled") or 0),
        int(item.get("probes_requested") or 0),
    ), reverse=True)
    selected = [item for item in public if item.get("type") == "ping"][:SUMMARY_LIMIT]
    fetcher = result_fetcher or fetch_json
    summaries, errors, group_rows = [], [], []
    for item in selected:
        mid = int(item["id"])
        for seconds in FALLBACK_WINDOW_SECONDS:
            start = stop - timedelta(seconds=seconds)
            query = urllib.parse.urlencode({
                "start": int(start.timestamp()), "stop": int(stop.timestamp()),
                "public_only": "true", "format": "json",
            })
            try:
                payload = fetcher(f"{BASE}{mid}/results/?{query}", MAX_RESULT_BYTES)
                summary = summarize_ping_results(mid, payload, start, stop, probe_info, item.get("af"))
                groups = summary.pop("groups")
                if summary["result_sample_count"]:
                    group_rows.extend({
                        "measurement_id": mid, "target": item.get("target"),
                        "window_start": summary["window_start"], "window_end": summary["window_end"],
                        "low_confidence": summary["low_confidence"], **group,
                    } for group in groups)
                    summaries.append(summary)
                break
            except Exception as exc:
                if "safety limit" in str(exc) and seconds != FALLBACK_WINDOW_SECONDS[-1]:
                    continue
                errors.append({"measurement_id": mid, "error": str(exc)[:300]})
                break
    registry = []
    for item in public:
        status = item.get("status")
        registry.append({
            "measurement_id": int(item["id"]),
            "measurement_url": f"https://atlas.ripe.net/measurements/{int(item['id'])}/",
            "type": item.get("type"),
            "description": item.get("description"),
            "target": item.get("target"),
            "af": item.get("af"),
            "status": status,
            "start_time": item.get("start_time"),
            "stop_time": item.get("stop_time"),
            "interval_seconds": item.get("interval"),
            "probes_requested": item.get("probes_requested"),
            "probes_scheduled": item.get("probes_scheduled"),
            "is_oneoff": item.get("is_oneoff"),
            "target_asn": item.get("target_asn"),
            "tags": item.get("tags") if isinstance(item.get("tags"), list) else [],
        })
    return {
        "schema_version": "1.0.0",
        "generated_at": stop.isoformat(),
        "source": "https://atlas.ripe.net/api/v2/measurements/?is_public=true&hidden=false&status=2&type=ping",
        "catalogue": {
            "public_measurement_count": len(registry),
            "pages_read": pages,
            **catalogue_meta,
        },
        "methodology": {
            "selection": f"Top {SUMMARY_LIMIT} of up to {CATALOGUE_LIMIT} ongoing public ping measurements by scheduled probe count",
            "catalogue_scope": "Ongoing public ping measurements only; this is a bounded partial catalogue, not a census.",
            "summary_window_hours": WINDOW_HOURS,
            "results_filter": "public_only=true",
            "latency": "Overall figures use all reply RTTs; groups use the median and p95 of per-probe medians",
            "loss": "Sent minus received, over results that sent packets; send failures are counted separately",
            "low_confidence": "Fewer than 80% of results sent any packet",
            "groups": "Country and origin ASN of probes in the current snapshot; groups under 5 probes are omitted",
            "transformation_version": TRANSFORMATION_VERSION,
            "limitations": [
                "The catalogue is a live paginated API, not an atomic snapshot.",
                "Only ongoing public ping measurements are included; other measurement types and stopped measurements are outside this partial catalogue.",
                "The window is up to 24 hours, shortened for very large results; compare rows only using their window_start and window_end.",
                "A missing result is not evidence of a network outage.",
                "Probe IDs are those observed in the returned public result samples, not a promise of the complete configured probe set.",
            ],
        },
        "measurements": registry,
        "ping_summaries": summaries,
        "summary_errors": errors,
        "group_rows": group_rows,
    }


def write_outputs(registry, output_dir):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    def atomic_json(path, value):
        fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(value, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
            os.replace(temporary, path)
        except Exception:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
            raise
    atomic_json(output_dir / "registry.json", {
        key: value for key, value in registry.items() if key not in ("ping_summaries", "group_rows")
    })
    atomic_json(output_dir / "ping-summaries.json", {
        "schema_version": registry["schema_version"],
        "generated_at": registry["generated_at"],
        "methodology": registry["methodology"],
        "count": len(registry["ping_summaries"]),
        "summaries": registry["ping_summaries"],
        "errors": registry["summary_errors"],
    })
    groups = registry.get("group_rows", [])
    atomic_json(output_dir / "groups.json", {"generated_at": registry["generated_at"], "count": len(groups), "groups": groups})
    table = io.StringIO(newline="")
    group_writer = csv.DictWriter(table, fieldnames=GROUP_COLUMNS, lineterminator="\n")
    group_writer.writeheader()
    group_writer.writerows(groups)
    (output_dir / "groups.csv").write_text(table.getvalue(), encoding="utf-8")
    output = io.StringIO(newline="")
    columns = [
        "measurement_id", "measurement_url", "window_start", "window_end",
        "transformation_version", "probe_count", "result_sample_count",
        "results_with_packets", "results_without_packets", "low_confidence",
        "probes_sending", "probes_without_reply",
        "packets_sent", "packets_lost", "packet_loss_percent", "rtt_sample_count",
        "rtt_min_ms", "rtt_mean_ms", "rtt_median_ms", "rtt_p95_ms", "rtt_max_ms",
        "probe_ids",
    ]
    writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for row in registry["ping_summaries"]:
        writer.writerow({**row, "probe_ids": ";".join(map(str, row["probe_ids"]))})
    (output_dir / "ping-summaries.csv").write_text(output.getvalue(), encoding="utf-8", newline="")


def validate_outputs(output_dir, require_healthy=False):
    """Validate published JSON/CSV feeds and optionally enforce operational health."""
    output_dir = Path(output_dir)
    registry = json.loads((output_dir / "registry.json").read_text(encoding="utf-8"))
    summaries = json.loads((output_dir / "ping-summaries.json").read_text(encoding="utf-8"))
    if registry.get("schema_version") != "1.0.0" or summaries.get("schema_version") != "1.0.0":
        raise ValueError("Unsupported measurement registry schema")
    measurements = registry.get("measurements")
    rows = summaries.get("summaries")
    if not isinstance(measurements, list) or not isinstance(rows, list):
        raise ValueError("Measurement registry arrays are missing")
    ids = [item.get("measurement_id") for item in measurements if isinstance(item, dict)]
    if len(ids) != len(measurements) or len(ids) != len(set(ids)):
        raise ValueError("Measurement IDs must be unique")
    if any(isinstance(mid, bool) or not isinstance(mid, int) or mid <= 0 for mid in ids):
        raise ValueError("Measurement IDs must be positive integers")
    known = set(ids)
    for row in rows:
        if not isinstance(row, dict) or row.get("measurement_id") not in known:
            raise ValueError("Summary references an unknown measurement")
        if row.get("measurement_url") != f"https://atlas.ripe.net/measurements/{row['measurement_id']}/":
            raise ValueError("Summary measurement URL is not canonical")
        probes = row.get("probe_ids")
        if not isinstance(probes, list) or probes != sorted(set(probes)):
            raise ValueError("Summary probe_ids must be sorted and unique")
        if row.get("probe_count") != len(probes):
            raise ValueError("Summary probe_count does not match probe_ids")
        if row.get("transformation_version") not in READABLE_VERSIONS:
            raise ValueError("Summary transformation version is missing or unsupported")
        start = datetime.fromisoformat(row["window_start"].replace("Z", "+00:00"))
        stop = datetime.fromisoformat(row["window_end"].replace("Z", "+00:00"))
        if start.tzinfo is None or stop.tzinfo is None or stop <= start:
            raise ValueError("Summary query window must be timezone-aware and increasing")
        if row.get("packets_lost", 0) > row.get("packets_sent", 0):
            raise ValueError("Packet loss count exceeds packets sent")
    with (output_dir / "ping-summaries.csv").open(encoding="utf-8", newline="") as handle:
        header = next(csv.reader(handle), [])
    if "measurement_id" not in header or "probe_ids" not in header:
        raise ValueError("Ping summary CSV is missing required columns")
    if summaries.get("count") != len(rows):
        raise ValueError("Ping summary count does not match rows")
    if require_healthy:
        if not measurements:
            raise ValueError("Measurement catalogue is empty")
        catalogue_meta = registry.get("catalogue") or {}
        if catalogue_meta.get("is_partial") is not True:
            raise ValueError("Measurement catalogue must declare its bounded partial scope")
        generated_at = registry.get("generated_at")
        if not isinstance(generated_at, str):
            raise ValueError("Measurement registry timestamp is missing")
        generated = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
        if generated.tzinfo is None:
            raise ValueError("Measurement registry timestamp must include a timezone")
        age_hours = (datetime.now(timezone.utc) - generated.astimezone(timezone.utc)).total_seconds() / 3600
        if age_hours > 18 or age_hours < -1:
            raise ValueError(f"Measurement registry is stale or has a future timestamp ({age_hours:.1f} hours)")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/measurements"))
    parser.add_argument("--validate", action="store_true", help="validate existing published registry files without contacting RIPE Atlas")
    parser.add_argument("--health", action="store_true", help="validate registry integrity, non-empty scope and freshness")
    parser.add_argument("--snapshot", type=Path, default=Path("data/observatory.json"))
    args = parser.parse_args()
    if args.validate or args.health:
        validate_outputs(args.output, require_healthy=args.health)
        print("Measurement registry validation passed.")
        return
    registry = build_registry(probe_info=load_probe_info(args.snapshot))
    write_outputs(registry, args.output)
    validate_outputs(args.output)
    print(json.dumps({
        "public_measurements": registry["catalogue"]["public_measurement_count"],
        "ping_summaries": len(registry["ping_summaries"]),
        "summary_errors": len(registry["summary_errors"]),
        "generated_at": registry["generated_at"],
    }, indent=2))


if __name__ == "__main__":
    main()