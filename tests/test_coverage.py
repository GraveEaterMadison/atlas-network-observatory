import unittest
from datetime import datetime, timezone

from collector.coverage import analyse, gini, load_population, to_csv
from collector.measurements import build_registry


def probe(country, asn, anchor=False, v6=None):
    return {"country": country, "asn_v4": asn, "asn_v6": v6, "is_anchor": anchor}


class CoverageTests(unittest.TestCase):
    population = {"AA": ("A", 1_000_000), "BB": ("B", 3_000_000)}

    def test_country_metrics_and_zero_probe_economies(self):
        report = analyse({"probes": [probe("AA", 1, True, 1), probe("AA", 1), probe("ZZ", 2)]}, self.population)
        rows = {row["country"]: row for row in report["countries"]}
        self.assertEqual(rows["AA"]["probes_per_million"], 2.0)
        self.assertEqual(rows["AA"]["effective_asns"], 1.0)
        self.assertEqual(rows["AA"]["ipv6_share"], 0.5)
        self.assertEqual(rows["BB"]["probe_shortfall"], 2)
        self.assertEqual(report["summary"]["population_share_without_probes"], 0.75)
        self.assertEqual(report["summary"]["unmatched_codes"], ["ZZ"])
        self.assertIn("probes_per_million", to_csv(report).splitlines()[0])

    def test_gini_bounds(self):
        self.assertAlmostEqual(gini([(1, 1), (1, 1)]), 0.0)
        self.assertAlmostEqual(gini([(1, 0), (1, 2)]), 0.5)

    def test_reference_population_loads(self):
        self.assertGreater(len(load_population()), 190)

    def test_oversized_results_retry_with_a_shorter_window(self):
        calls = []

        def fetcher(url, limit):
            calls.append(url)
            if len(calls) == 1:
                raise RuntimeError("Response exceeded the safety limit")
            return [{"prb_id": 1, "sent": 1, "rcvd": 1, "result": [{"rtt": 5}]}]

        now = datetime(2026, 1, 2, tzinfo=timezone.utc)
        item = {"id": 1, "type": "ping", "is_public": True}
        registry = build_registry(now, [item], fetcher)
        self.assertEqual(len(calls), 2)
        self.assertEqual(registry["summary_errors"], [])
        self.assertEqual(registry["ping_summaries"][0]["window_start"], "2026-01-01T23:00:00+00:00")


if __name__ == "__main__":
    unittest.main()
