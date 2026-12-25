"""Probe coverage relative to population, derived from one ATLAS snapshot.

Method and limitations: docs/METHODOLOGY.md. Population: World Bank
SP.POP.TOTL (2025), packaged by github.com/datasets/population.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
from collections import Counter, defaultdict
from pathlib import Path

POPULATION = Path(__file__).with_name("population.csv")
COLUMNS = ("country", "name", "population", "probes", "anchors", "probes_per_million",
           "distinct_asns_v4", "top_asn_share", "effective_asns", "ipv6_share", "probe_shortfall")


def load_population(path=POPULATION):
    with Path(path).open(encoding="utf-8", newline="") as handle:
        return {row["iso2"]: (row["name"], int(row["population"])) for row in csv.DictReader(handle)}


def gini(pairs):
    """Population-weighted Gini of probes per person. pairs: (population, probes)."""
    ordered = sorted(pairs, key=lambda item: item[1] / item[0])
    people = sum(p for p, _ in ordered)
    probes = sum(n for _, n in ordered)
    if not people or not probes:
        return None
    area = cumulative = 0.0
    for population, count in ordered:
        step = count / probes
        area += (population / people) * (2 * cumulative + step)
        cumulative += step
    return 1 - area


def analyse(snapshot, population=None):
    population = population or load_population()
    by_country = defaultdict(list)
    for probe in snapshot["probes"]:
        if probe.get("country"):
            by_country[probe["country"]].append(probe)

    matched = {code: by_country.get(code, []) for code in population}
    people = sum(size for _, size in population.values())
    placed = sum(len(records) for records in matched.values())
    rows = []
    for code in sorted(set(population) | set(by_country)):
        records = by_country.get(code, [])
        name, size = population.get(code, (code, None))
        asns = Counter(p["asn_v4"] for p in records if p.get("asn_v4"))
        with_asn = sum(asns.values())
        concentration = sum((n / with_asn) ** 2 for n in asns.values()) if with_asn else None
        rows.append({
            "country": code,
            "name": name,
            "population": size,
            "probes": len(records),
            "anchors": sum(bool(p.get("is_anchor")) for p in records),
            "probes_per_million": round(len(records) / size * 1e6, 4) if size else None,
            "distinct_asns_v4": len(asns),
            "top_asn_share": round(max(asns.values()) / with_asn, 4) if with_asn else None,
            "effective_asns": round(1 / concentration, 2) if concentration else None,
            "ipv6_share": round(sum(bool(p.get("asn_v6")) for p in records) / len(records), 4) if records else None,
            # Probes needed to reach this population's proportional share.
            "probe_shortfall": max(0, round(placed * size / people - len(records))) if size else None,
        })

    empty = [code for code, records in matched.items() if not records]
    value = gini([(population[code][1], len(records)) for code, records in matched.items()])
    return {
        "schema_version": "1.0.0",
        "generated_at": snapshot.get("generated_at"),
        "snapshot_sha256": snapshot.get("sha256"),
        "population_source": {"indicator": "World Bank SP.POP.TOTL", "year": 2025},
        "summary": {
            "economies_with_population": len(population),
            "economies_without_probes": len(empty),
            "population_share_without_probes": round(sum(population[c][1] for c in empty) / people, 6),
            "population_gini": round(value, 4) if value is not None else None,
            "matched_probes": placed,
            "unmatched_probes": len(snapshot["probes"]) - placed,
            "unmatched_codes": sorted(set(by_country) - set(population)),
        },
        "countries": rows,
    }


def to_csv(report):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(report["countries"])
    return output.getvalue()


def write_report(snapshot, directory):
    report = analyse(snapshot)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "coverage.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    (directory / "coverage.csv").write_text(to_csv(report), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=Path("data/observatory.json"))
    parser.add_argument("--output", type=Path, default=Path("coverage"))
    args = parser.parse_args()
    report = write_report(json.loads(args.snapshot.read_text(encoding="utf-8")), args.output)
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()
