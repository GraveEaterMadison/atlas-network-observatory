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
TRANSFORMATION_VERSION = "1.0.0"
CATALOGUE_MAX_PAGES = 20
CATALOGUE_PAGE_SIZE = 500
SUMMARY_LIMIT = 8
WINDOW_HOURS = 24
MAX_RESULT_BYTES = 12 * 1024 * 1024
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


def fetch_catalogue(max_pages=CATALOGUE_MAX_PAGES):
    """Return all public catalogue records within a hard page bound."""
    records, seen, page = [], set(), 1
    while page <= max_pages:
        query = urllib.parse.urlencode({
            "is_public": "true", "hidden": "false", "page": page,
            "page_size": CATALOGUE_PAGE_SIZE, "fields": FIELDS,
            "format": "json", "sort": "-probes_scheduled",
        })
        payload = fetch_json(BASE + "?" + query)
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise RuntimeError("Unexpected RIPE Atlas measurement catalogue response")
        for item in payload["results"]:
            if not isinstance(item, dict) or item.get("is_public") is not True:
                continue
            mid = item.get("id")
            if isinstance(mid, int) and not isinstance(mid, bool) and mid > 0 and mid not in seen:
                seen.add(mid)
                records.append(item)
        if not payload.get("next") or not payload["results"]:
            return records, page
        page += 1
    raise RuntimeError("Measurement catalogue page limit reached; refusing incomplete publication")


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


def summarize_ping_results(measurement_id, payload, start, stop):
    """Summarize raw ping packet RTTs; RTT values are seconds in RIPE Atlas results."""
    if not isinstance(payload, list):
        raise ValueError("Measurement results must be a JSON array")
    rtts_ms, probes = [], set()
    samples = packets_sent = packets_lost = 0
    for row in payload:
        if not isinstance(row, dict):
            continue
        probe_id = row.get("prb_id")
        if isinstance(probe_id, int) and not isinstance(probe_id, bool) and probe_id > 0:
            probes.add(probe_id)
        packets = row.get("result")
        if not isinstance(packets, list):
            continue
        samples += 1
        for packet in packets:
            if not isinstance(packet, dict):
                packets_sent += 1
                packets_lost += 1
                continue
            packets_sent += 1
            value = packet.get("rtt")
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0:
                rtts_ms.append(float(value) * 1000.0)
            else:
                packets_lost += 1
    return {
        "measurement_id": measurement_id,
        "measurement_url": f"https://atlas.ripe.net/measurements/{measurement_id}/",
        "window_start": start.isoformat(),
        "window_end": stop.isoformat(),
        "transformation_version": TRANSFORMATION_VERSION,
        "probe_ids": sorted(probes),
        "probe_count": len(probes),
        "result_sample_count": samples,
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
        "source_url": f"{BASE}{measurement_id}/results/?start={int(start.timestamp())}&stop={int(stop.timestamp())}&public_only=true",
    }


def build_registry(now=None, catalogue=None, result_fetcher=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    stop = now.astimezone(timezone.utc).replace(microsecond=0)
    start = stop - timedelta(hours=WINDOW_HOURS)
    if catalogue is None:
        catalogue, pages = fetch_catalogue()
    else:
        pages = 1
    public = [item for item in catalogue if isinstance(item, dict) and item.get("is_public") is True]
    public.sort(key=lambda item: (
        int(item.get("probes_scheduled") or 0),
        int(item.get("probes_requested") or 0),
    ), reverse=True)
    selected = [item for item in public if item.get("type") == "ping"][:SUMMARY_LIMIT]
    fetcher = result_fetcher or fetch_json
    summaries, errors = [], []
    for item in selected:
        mid = int(item["id"])
        query = urllib.parse.urlencode({
            "start": int(start.timestamp()), "stop": int(stop.timestamp()),
            "public_only": "true", "format": "json",
        })
        url = f"{BASE}{mid}/results/?{query}"
        try:
            payload = fetcher(url, MAX_RESULT_BYTES)
            summary = summarize_ping_results(mid, payload, start, stop)
            if summary["result_sample_count"]:
                summaries.append(summary)
        except Exception as exc:
            errors.append({"measurement_id": mid, "error": str(exc)[:300]})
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
        "source": "https://atlas.ripe.net/api/v2/measurements/?is_public=true&hidden=false",
        "catalogue": {"public_measurement_count": len(registry), "pages_read": pages,
                      "page_size": CATALOGUE_PAGE_SIZE, "page_limit": CATALOGUE_MAX_PAGES},
        "methodology": {
            "selection": f"Top {SUMMARY_LIMIT} public ping measurements by scheduled probe count",
            "summary_window_hours": WINDOW_HOURS,
            "results_filter": "public_only=true",
            "latency": "All packet RTT values; RIPE Atlas seconds converted to milliseconds",
            "loss": "Packets without a valid RTT divided by all returned packet entries",
            "transformation_version": TRANSFORMATION_VERSION,
            "limitations": [
                "The catalogue is a live paginated API, not an atomic snapshot.",
                "Only public ping results are summarized; other measurement types are catalogued but not reduced to latency/loss.",
                "The 24-hour result window may contain no samples for stopped or intermittent measurements.",
                "A missing result is not evidence of a network outage.",
                "Probe IDs are those observed in the returned public result samples, not a promise of the complete configured probe set.",
            ],
        },
        "measurements": registry,
        "ping_summaries": summaries,
        "summary_errors": errors,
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
        key: value for key, value in registry.items() if key != "ping_summaries"
    })
    atomic_json(output_dir / "ping-summaries.json", {
        "schema_version": registry["schema_version"],
        "generated_at": registry["generated_at"],
        "methodology": registry["methodology"],
        "count": len(registry["ping_summaries"]),
        "summaries": registry["ping_summaries"],
        "errors": registry["summary_errors"],
    })
    output = io.StringIO(newline="")
    columns = [
        "measurement_id", "measurement_url", "window_start", "window_end",
        "transformation_version", "probe_count", "result_sample_count",
        "packets_sent", "packets_lost", "packet_loss_percent", "rtt_sample_count",
        "rtt_min_ms", "rtt_mean_ms", "rtt_median_ms", "rtt_p95_ms", "rtt_max_ms",
        "probe_ids",
    ]
    writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for row in registry["ping_summaries"]:
        writer.writerow({**row, "probe_ids": ";".join(map(str, row["probe_ids"]))})
    (output_dir / "ping-summaries.csv").write_text(output.getvalue(), encoding="utf-8", newline="")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/measurements"))
    args = parser.parse_args()
    registry = build_registry()
    write_outputs(registry, args.output)
    print(json.dumps({
        "public_measurements": registry["catalogue"]["public_measurement_count"],
        "ping_summaries": len(registry["ping_summaries"]),
        "summary_errors": len(registry["summary_errors"]),
        "generated_at": registry["generated_at"],
    }, indent=2))


if __name__ == "__main__":
    main()
