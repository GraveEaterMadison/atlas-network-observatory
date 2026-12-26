"""Keep one row per economy per UTC day, built only from observations actually collected."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from collector.coverage import analyse

COVERAGE_COLUMNS = ("date", "country", "probes", "anchors", "probes_per_million", "distinct_asns_v4", "snapshot")
LATENCY_COLUMNS = ("date", "measurement_id", "target", "country", "probes", "probes_with_reply",
                   "rtt_median_ms", "loss_percent", "low_confidence")


def upsert(path, columns, keys, rows):
    """Merge rows into a CSV; a later observation replaces the same key."""
    path = Path(path)
    table = {}
    if path.is_file():
        with path.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                table[tuple(row[k] for k in keys)] = row
    for row in rows:
        clean = {c: "" if row.get(c) is None else str(row.get(c)) for c in columns}
        table[tuple(clean[k] for k in keys)] = clean
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(table[key] for key in sorted(table))


def update(data):
    data = Path(data)
    snapshot = json.loads((data / "observatory.json").read_text(encoding="utf-8"))
    report = analyse(snapshot)
    day = report["generated_at"][:10]
    upsert(data / "trends" / "coverage.csv", COVERAGE_COLUMNS, ("date", "country"), [
        {**row, "date": day, "snapshot": (report["snapshot_sha256"] or "")[:16]}
        for row in report["countries"]
    ])
    groups_path = data / "measurements" / "groups.json"
    groups = json.loads(groups_path.read_text(encoding="utf-8"))["groups"] if groups_path.is_file() else []
    upsert(data / "trends" / "latency.csv", LATENCY_COLUMNS, ("date", "measurement_id", "country"), [
        {**g, "date": g["window_end"][:10], "country": g["group"]}
        for g in groups if g["group_type"] == "country"
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    update(parser.parse_args().data)


if __name__ == "__main__":
    main()
