"""ATLAS public RIPE Atlas + RIPEstat snapshot collector (stdlib only)."""
from __future__ import annotations
import argparse, gzip, hashlib, json, os, re, tempfile, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from collector.validation import validate_snapshot
from collector.temporal import build_delta, events_csv, snapshot_release_url, update_delta_release_urls

UA = "ATLAS-Network-Observatory/0.1 (+https://github.com/GraveEaterMadison/atlas-network-observatory)"
ATLAS = "https://atlas.ripe.net/api/v2/probes/"
RIPESTAT = "https://stat.ripe.net/data/as-overview/data.json"
SCHEMA = "1.0.0"
FIELDS = "asn_v4,asn_v6,country_code,geometry,status,is_anchor,is_public,first_connected,last_connected,firmware_version"

def get_json(url, retries=3):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                if response.status != 200:
                    raise RuntimeError(f"HTTP {response.status}: {url}")
                value = json.loads(response.read().decode("utf-8"))
                if not isinstance(value, dict):
                    raise RuntimeError(f"Expected JSON object: {url}")
                return value
        except urllib.error.HTTPError as exc:
            if (exc.code == 429 or exc.code >= 500) and attempt < retries:
                time.sleep(min(2 ** attempt, 12)); continue
            raise RuntimeError(f"Upstream HTTP {exc.code}: {url}") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            if attempt < retries:
                time.sleep(min(2 ** attempt, 12)); continue
            raise RuntimeError(f"Upstream request failed: {url}: {exc}") from exc
    raise RuntimeError(f"Retries exhausted: {url}")

def fetch_probes(max_pages=500, connected_only=True):
    records_by_id, page, duplicate_count = {}, 1, 0
    while page <= max_pages:
        query = {"is_public":"true","page":page,"page_size":500,"fields":FIELDS,"format":"json"}
        if connected_only:
            query["status"] = "1"
        params = urllib.parse.urlencode(query)
        payload = get_json(f"{ATLAS}?{params}")
        results = payload.get("results")
        if not isinstance(results, list):
            raise RuntimeError("RIPE Atlas response has no results array")
        for p in results:
            if not isinstance(p, dict) or p.get("is_public") is not True:
                continue
            # RIPE Atlas probe IDs are positive JSON integers. Do not coerce
            # strings, floats or booleans (bool is an int subclass in Python).
            probe_id = p.get("id")
            if isinstance(probe_id, bool) or not isinstance(probe_id, int) or probe_id <= 0:
                continue
            def num(v):
                return float(v) if isinstance(v, (int,float)) and not isinstance(v,bool) else None
            geometry = p.get("geometry")
            coordinates = geometry.get("coordinates") if isinstance(geometry, dict) else None
            longitude = num(coordinates[0]) if isinstance(coordinates, list) and len(coordinates) >= 2 else None
            latitude = num(coordinates[1]) if isinstance(coordinates, list) and len(coordinates) >= 2 else None
            # RIPE Atlas GeoJSON coordinates are [longitude, latitude].
            pid = probe_id
            record = {
                "id":pid,"asn_v4":p.get("asn_v4"),"asn_v6":p.get("asn_v6"),
                "country":p.get("country_code"),"latitude":latitude,
                "longitude":longitude,"status":p.get("status"),
                "is_anchor":bool(p.get("is_anchor",False)),
                "first_connected":p.get("first_connected"),"last_connected":p.get("last_connected"),
                "firmware_version":p.get("firmware_version"),
                "source_url":f"https://atlas.ripe.net/probes/{pid}/"
            }
            if pid in records_by_id:
                duplicate_count += 1
            # The API is live while pages are read; keep the latest copy seen.
            records_by_id[pid] = record
        if not payload.get("next") or not results:
            return list(records_by_id.values()), page, duplicate_count
        page += 1
    raise RuntimeError("Probe page limit reached; refusing to publish an incomplete census")

def ripestat_data(payload, endpoint):
    """Validate RIPEstat's common response envelope before consuming its data.

    RIPEstat reports application errors inside HTTP-successful JSON responses.
    Refuse unsuccessful calls and endpoint versions marked deprecated or
    development so an error payload cannot be published as an empty ASN.
    Older fixtures without optional envelope metadata remain supported.
    """
    if not isinstance(payload, dict):
        raise RuntimeError(f"{endpoint}: response must be a JSON object")
    status = payload.get("status")
    if status is not None and status != "ok":
        raise RuntimeError(f"{endpoint}: RIPEstat status={status!r}: {payload.get('message', '')}")
    status_code = payload.get("status_code")
    if status_code is not None and (
        isinstance(status_code, bool) or not isinstance(status_code, int)
        or not 200 <= status_code < 300
    ):
        raise RuntimeError(f"{endpoint}: RIPEstat status_code={status_code!r}: {payload.get('message', '')}")
    call_status = payload.get("data_call_status")
    supported_status = (
        call_status == "supported"
        or (
            isinstance(call_status, str)
            and re.fullmatch(r"supported - based on \d+\.\d+", call_status) is not None
        )
    )
    if call_status is not None and not supported_status:
        raise RuntimeError(f"{endpoint}: RIPEstat data_call_status={call_status!r}")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise RuntimeError(f"{endpoint}: RIPEstat data field must be an object")
    return data


def _ranked_asns(asns, limit=50):
    """Keep source rank order while removing duplicates and invalid identifiers."""
    ranked = dict.fromkeys(
        int(asn) for asn in asns
        if isinstance(asn, int) and not isinstance(asn, bool) and asn > 0
    )
    return list(ranked)[:limit]


def fetch_asns(asns):
    selected = _ranked_asns(asns)
    output, errors = [], []

    def fetch_one(asn):
        query = urllib.parse.urlencode({"resource": f"AS{asn}", "sourceapp": "atlas-network-observatory"})
        payload = get_json(f"{RIPESTAT}?{query}")
        data = ripestat_data(payload, "as-overview")
        return {
            "asn": asn,
            "holder": data.get("holder"),
            "announced": data.get("announced"),
            "query_time": payload.get("time"),
            "response_metadata": {
                "data_call_name": payload.get("data_call_name"),
                "data_call_status": payload.get("data_call_status"),
                "version": payload.get("version"),
                "cached": payload.get("cached"),
            },
            "source_url": f"https://stat.ripe.net/AS{asn}",
        }

    # RIPEstat permits up to eight concurrent requests per source IP; stay below that.
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(fetch_one, asn): asn for asn in selected}
        for future in as_completed(futures):
            asn = futures[future]
            try:
                output.append(future.result())
            except Exception as exc:
                errors.append(f"AS{asn}: {exc}")

    output.sort(key=lambda item: item["asn"])
    if not output:
        # Keep the last-known-good snapshot protected, but surface enough
        # upstream context to diagnose a complete RIPEstat outage from CI logs.
        # Bound the message so a large failure set cannot flood workflow logs.
        details = "; ".join(error[:300] for error in errors[:5])
        omitted = max(0, len(errors) - 5)
        if omitted:
            details += f"; and {omitted} more ASN failures"
        suffix = f": {details}" if details else ""
        raise RuntimeError(f"RIPEstat returned no usable ASN records{suffix}")
    return output, errors

def fetch_routing(asns):
    """Collect bounded RIPEstat routing-status and announced-prefix observations."""
    selected = _ranked_asns(asns)
    output, errors = [], []

    def fetch_one(asn):
        resource = f"AS{asn}"
        common = {"resource": resource, "sourceapp": "atlas-network-observatory"}
        status_url = "https://stat.ripe.net/data/routing-status/data.json?" + urllib.parse.urlencode(common)
        prefixes_url = "https://stat.ripe.net/data/announced-prefixes/data.json?" + urllib.parse.urlencode(common)
        status_payload = get_json(status_url)
        prefixes_payload = get_json(prefixes_url)
        status_data = ripestat_data(status_payload, "routing-status")
        prefix_data = ripestat_data(prefixes_payload, "announced-prefixes")
        prefixes = sorted({item.get("prefix") for item in prefix_data.get("prefixes", [])
                           if isinstance(item, dict) and isinstance(item.get("prefix"), str)})
        return {
            "asn": asn,
            "query_time": status_payload.get("time") or status_data.get("query_time"),
            "routing_status": {
                "first_seen": status_data.get("first_seen"),
                "last_seen": status_data.get("last_seen"),
                "visibility": status_data.get("visibility") or {},
                "announced_space": status_data.get("announced_space") or {},
                "observed_neighbours": status_data.get("observed_neighbours"),
            },
            "announced_prefixes": prefixes,
            "prefix_query": {
                "query_starttime": prefix_data.get("query_starttime"),
                "query_endtime": prefix_data.get("query_endtime"),
                "min_peers_seeing": 10,
            },
            "sources": {"routing_status": status_url, "announced_prefixes": prefixes_url},
            "response_versions": {
                "routing_status": status_payload.get("version"),
                "announced_prefixes": prefixes_payload.get("version"),
            },
        }

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(fetch_one, asn): asn for asn in selected}
        for future in as_completed(futures):
            asn = futures[future]
            try:
                output.append(future.result())
            except Exception as exc:
                errors.append(f"AS{asn}: {exc}")
    output.sort(key=lambda item: item["asn"])
    if not output:
        raise RuntimeError("RIPEstat routing endpoints returned no usable records")
    return output, errors


def delta_filename(timestamp, digest):
    """Return a lexically sortable UTC timestamped delta filename."""
    observed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if observed.tzinfo is None:
        raise ValueError("delta timestamp must include a timezone")
    stamp = observed.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    return f"{stamp}-{digest[:12]}.json"


def atomic_write_gzip(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as raw:
            with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as handle:
                handle.write(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8"))
        os.replace(tmp, path)
    except Exception:
        try: os.unlink(tmp)
        except FileNotFoundError: pass
        raise


def atomic_write_text(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(value)
        os.replace(tmp, path)
    except Exception:
        try: os.unlink(tmp)
        except FileNotFoundError: pass
        raise


def atomic_write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(value,f,indent=2,ensure_ascii=False); f.write("\n")
        os.replace(tmp,path)
    except Exception:
        try: os.unlink(tmp)
        except FileNotFoundError: pass
        raise

def run(out):
    probes, pages, duplicate_probe_records = fetch_probes()
    # The public probe inventory has grown beyond the previous 50,000-record cap.
    # Keep a generous hard stop while retaining the incomplete-census guard.
    probe_states, state_pages, state_duplicates = fetch_probes(max_pages=500, connected_only=False)
    if not probes:
        raise RuntimeError("No public connected probes returned; keeping previous snapshot")
    countries = Counter(p["country"] for p in probes if p["country"])
    asn_counts = Counter(p["asn_v4"] for p in probes if p["asn_v4"])
    summary_asns = [{"asn":int(k),"probes":v} for k,v in asn_counts.most_common(50)]
    asns, errors = fetch_asns([x["asn"] for x in summary_asns])
    routing, routing_errors = fetch_routing([x["asn"] for x in summary_asns])
    now = datetime.now(timezone.utc).isoformat()
    core = {
      "schema_version":SCHEMA,"generated_at":now,
      "sources":{"ripe_atlas":{"collected_at":now,"url":ATLAS,"pages_read":pages,
                               "probe_state_pages_read":state_pages},
                 "ripestat":{"collected_at":now,"url":RIPESTAT,"records":len(asns)},
                 "ripestat_routing":{"collected_at":now,"records":len(routing)}},
      "summary":{"probe_count":len(probes),"anchor_count":sum(p["is_anchor"] for p in probes),
                 "country_count":len(countries),
                 "countries":[{"code":k,"probes":v} for k,v in countries.most_common()],
                 "asns":summary_asns},
      "probes":probes,"probe_states":probe_states,"asns":asns,"routing":routing,
      "quality":{"pagination_complete":True,"census_is_snapshot_consistent":False,
                 "duplicate_probe_records":duplicate_probe_records,"probe_state_duplicate_records":state_duplicates,
                 "probe_state_pagination_complete":True,"public_records_only":True,
                 "coordinates_are_source_obfuscated":True,"coordinate_geometry_requested":True,"ripestat_partial_errors":errors,
                 "ripestat_routing_partial_errors":routing_errors}
    }
    canonical=json.dumps(core,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
    digest=hashlib.sha256(canonical).hexdigest()
    snapshot={**core,"sha256":digest}
    # Validate the complete candidate before touching either last-known-good file.
    validate_snapshot(snapshot)
    old_path=out/"observatory.json"
    history_path=out/"history.json"
    snapshots_dir = out / "snapshots"
    deltas_dir = out / "deltas"
    snapshots_dir.mkdir(parents=True, exist_ok=True)
    deltas_dir.mkdir(parents=True, exist_ok=True)
    previous = None
    if old_path.exists():
        try:
            candidate = json.loads(old_path.read_text(encoding="utf-8"))
            validate_snapshot(candidate)
            if candidate.get("sha256") != digest:
                previous = candidate
        except (OSError, json.JSONDecodeError, ValueError):
            previous = None
    archive_name = f"{digest}.json.gz"
    archive_path = snapshots_dir / archive_name
    if not archive_path.exists():
        atomic_write_gzip(archive_path, snapshot)
    if previous is not None:
        previous_name = f"{previous['sha256']}.json.gz"
        previous_path = snapshots_dir / previous_name
        if not previous_path.exists():
            atomic_write_gzip(previous_path, previous)
        previous_url = snapshot_release_url(previous["generated_at"], previous["sha256"])
        current_url = snapshot_release_url(now, digest)
        delta = build_delta(previous, snapshot, previous_url, current_url)
        delta_name = delta_filename(now, digest)
        atomic_write(deltas_dir / delta_name, delta)
        delta_files = sorted(deltas_dir.glob("*.json"))
        for stale in delta_files[:-180]:
            stale.unlink()
        all_events = []
        for path in sorted(deltas_dir.glob("*.json")):
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
                value = update_delta_release_urls(value)
                atomic_write(path, value)
                all_events.extend(value.get("events", []))
            except (OSError, json.JSONDecodeError):
                continue
        atomic_write(out / "api" / "events.json", {
            "schema_version": "1.0.0", "generated_at": now,
            "count": len(all_events), "deltas_retained": min(len(delta_files), 180),
            "events": all_events,
        })
        atomic_write_text(out / "api" / "events.csv", events_csv(all_events))
    history=[]
    if history_path.exists():
        try:
            history=json.loads(history_path.read_text(encoding="utf-8"))
            if not isinstance(history,list): history=[]
        except (OSError,json.JSONDecodeError): history=[]
    if not history or history[-1].get("sha256") != digest:
        history.append({"generated_at":now,"sha256":digest,"probe_count":len(probes),"country_count":len(countries)})
    atomic_write(old_path,snapshot)
    atomic_write(history_path,history[-180:])
    return snapshot

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=Path("data"))
    args=parser.parse_args()
    result=run(args.output)
    print(json.dumps({"generated_at":result["generated_at"],"probes":result["summary"]["probe_count"],
                      "countries":result["summary"]["country_count"],"sha256":result["sha256"]},indent=2))

if __name__ == "__main__":
    main()
