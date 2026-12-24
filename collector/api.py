"""Query archived ATLAS temporal events and export reproducible JSON or CSV."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from collector.temporal import events_csv, flatten_events


def load_events(data_dir):
    deltas_dir = Path(data_dir) / "deltas"
    deltas = []
    if deltas_dir.exists():
        for path in sorted(deltas_dir.glob("*.json")):
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(value, dict) and isinstance(value.get("events"), list):
                    deltas.append(value)
            except (OSError, json.JSONDecodeError):
                continue
    return list(flatten_events(deltas))


def query_events(events, since=None, until=None, event_type=None, country=None, asn=None, probe_id=None):
    def parse(value):
        if not value:
            return None
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
    start, end = parse(since), parse(until)
    output = []
    for event in events:
        observed = parse(event.get("observed_at"))
        subject = event.get("subject", {})
        change = event.get("change", {})
        if start and (observed is None or observed < start): continue
        if end and (observed is None or observed > end): continue
        if event_type and event.get("event_type") != event_type: continue
        if country and not any(country in json.dumps(v) for k, v in change.items() if k == "country"): continue
        if asn is not None:
            if subject.get("type") == "asn":
                if subject.get("id") != asn:
                    continue
            elif subject.get("type") == "probe":
                changed_asns = (
                    change.get("asn_v4"), change.get("asn_v6")
                )
                if not any(
                    isinstance(value, dict) and asn in (value.get("from"), value.get("to"))
                    for value in changed_asns
                ):
                    continue
            else:
                continue
        if probe_id is not None and (subject.get("type") != "probe" or str(subject.get("id")) != str(probe_id)): continue
        output.append(event)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--since")
    parser.add_argument("--until")
    parser.add_argument("--type", dest="event_type", choices=("source_change", "observation_gap", "inferred_anomaly"))
    parser.add_argument("--country")
    parser.add_argument("--asn", type=int)
    parser.add_argument("--probe-id", type=int)
    parser.add_argument("--format", choices=("json", "csv"), default="json")
    args = parser.parse_args()
    events = query_events(load_events(args.data), args.since, args.until, args.event_type,
                          args.country, args.asn, args.probe_id)
    if args.format == "csv":
        print(events_csv(events), end="")
    else:
        print(json.dumps({"count": len(events), "events": events}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
