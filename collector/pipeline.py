"""ATLAS public RIPE Atlas + RIPEstat snapshot collector (stdlib only)."""
from __future__ import annotations
import argparse, hashlib, json, os, tempfile, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from collector.validation import validate_snapshot

UA = "ATLAS-Network-Observatory/0.1 (+https://github.com/GraveEaterMadison/atlas-network-observatory)"
ATLAS = "https://atlas.ripe.net/api/v2/probes/"
RIPESTAT = "https://stat.ripe.net/data/as-overview/data.json"
SCHEMA = "1.0.0"
FIELDS = "asn_v4,asn_v6,country_code,latitude,longitude,status,is_anchor,is_public,first_connected,last_connected,firmware_version"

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

def fetch_probes(max_pages=30):
    records_by_id, page, duplicate_count = {}, 1, 0
    while page <= max_pages:
        params = urllib.parse.urlencode({"is_public":"true","status":"1","page":page,"page_size":500,"fields":FIELDS,"format":"json"})
        payload = get_json(f"{ATLAS}?{params}")
        results = payload.get("results")
        if not isinstance(results, list):
            raise RuntimeError("RIPE Atlas response has no results array")
        for p in results:
            if not isinstance(p, dict) or p.get("is_public") is not True or p.get("id") is None:
                continue
            def num(v):
                return float(v) if isinstance(v, (int,float)) and not isinstance(v,bool) else None
            pid = int(p["id"])
            record = {
                "id":pid,"asn_v4":p.get("asn_v4"),"asn_v6":p.get("asn_v6"),
                "country":p.get("country_code"),"latitude":num(p.get("latitude")),
                "longitude":num(p.get("longitude")),"status":p.get("status"),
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

def fetch_asns(asns):
    selected = sorted(set(int(a) for a in asns if isinstance(a, int) and a > 0))[:24]
    output, errors = [], []

    def fetch_one(asn):
        query = urllib.parse.urlencode({"resource": f"AS{asn}", "sourceapp": "atlas-network-observatory"})
        payload = get_json(f"{RIPESTAT}?{query}")
        data = payload.get("data") or {}
        return {
            "asn": asn,
            "holder": data.get("holder"),
            "announced": data.get("announced"),
            "query_time": payload.get("time"),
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
        raise RuntimeError("RIPEstat returned no usable ASN records")
    return output, errors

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
    if not probes:
        raise RuntimeError("No public connected probes returned; keeping previous snapshot")
    countries = Counter(p["country"] for p in probes if p["country"])
    asn_counts = Counter(p["asn_v4"] for p in probes if p["asn_v4"])
    summary_asns = [{"asn":int(k),"probes":v} for k,v in asn_counts.most_common(50)]
    asns, errors = fetch_asns([x["asn"] for x in summary_asns])
    now = datetime.now(timezone.utc).isoformat()
    core = {
      "schema_version":SCHEMA,"generated_at":now,
      "sources":{"ripe_atlas":{"collected_at":now,"url":ATLAS,"pages_read":pages},
                 "ripestat":{"collected_at":now,"url":RIPESTAT,"records":len(asns)}},
      "summary":{"probe_count":len(probes),"anchor_count":sum(p["is_anchor"] for p in probes),
                 "country_count":len(countries),
                 "countries":[{"code":k,"probes":v} for k,v in countries.most_common()],
                 "asns":summary_asns},
      "probes":probes,"asns":asns,
      "quality":{"pagination_complete":True,"census_is_snapshot_consistent":False,
                 "duplicate_probe_records":duplicate_probe_records,"public_records_only":True,
                 "coordinates_are_source_obfuscated":True,"ripestat_partial_errors":errors}
    }
    canonical=json.dumps(core,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
    digest=hashlib.sha256(canonical).hexdigest()
    snapshot={**core,"sha256":digest}
    # Validate the complete candidate before touching either last-known-good file.
    validate_snapshot(snapshot)
    old_path=out/"observatory.json"
    history_path=out/"history.json"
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
