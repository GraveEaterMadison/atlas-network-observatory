import csv
import json
import tempfile
import urllib.parse
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from collector import measurements


class MeasurementRegistryTests(unittest.TestCase):
    def test_ping_summary_has_sample_counts_probe_set_and_reproducible_window(self):
        start = datetime(2026, 12, 12, tzinfo=timezone.utc)
        stop = datetime(2026, 12, 13, tzinfo=timezone.utc)
        result = measurements.summarize_ping_results(123, [
            {"prb_id": 10, "result": [{"rtt": 10.0}, {"x": "*"}]},
            {"prb_id": 11, "result": [{"rtt": 20.0}, {"rtt": 30.0}]},
        ], start, stop)
        self.assertEqual(result["probe_ids"], [10, 11])
        self.assertEqual(result["probe_count"], 2)
        self.assertEqual(result["result_sample_count"], 2)
        self.assertEqual(result["packets_sent"], 4)
        self.assertEqual(result["packets_lost"], 1)
        self.assertEqual(result["packet_loss_percent"], 25.0)
        self.assertEqual(result["rtt_sample_count"], 3)
        self.assertEqual(result["rtt_mean_ms"], 20.0)
        self.assertEqual(result["rtt_median_ms"], 20.0)
        self.assertEqual(result["window_start"], start.isoformat())
        self.assertEqual(result["window_end"], stop.isoformat())
        self.assertEqual(result["transformation_version"], "1.0.0")

    def test_ping_summary_uses_source_packet_counters_and_supports_legacy_results(self):
        start = datetime(2026, 12, 12, tzinfo=timezone.utc)
        stop = datetime(2026, 12, 13, tzinfo=timezone.utc)
        result = measurements.summarize_ping_results(321, [
            {"prb_id": 20, "sent": 4, "rcvd": 3,
             "result": [{"rtt": 5.0}, {"rtt": 6.0}, {"rtt": 7.0}, {"x": "*"}]},
            {"prb_id": 21, "sent": 2, "rcvd": 1, "avg": 8.0},
        ], start, stop)
        self.assertEqual(result["packets_sent"], 6)
        self.assertEqual(result["packets_lost"], 2)
        self.assertEqual(result["packet_loss_percent"], 33.3333)
        self.assertEqual(result["rtt_sample_count"], 3)
        self.assertEqual(result["probe_ids"], [20, 21])
        self.assertEqual(result["result_sample_count"], 2)

    def test_registry_catalogues_public_types_but_summarizes_only_ping(self):
        now = datetime(2026, 12, 13, tzinfo=timezone.utc)
        catalogue = [
            {"id": 1, "type": "ping", "is_public": True, "probes_scheduled": 10,
             "description": "Public ping", "target": "example.net"},
            {"id": 2, "type": "traceroute", "is_public": True, "probes_scheduled": 20},
            {"id": 3, "type": "ping", "is_public": False, "probes_scheduled": 100},
        ]
        def fetcher(url, limit):
            self.assertIn("public_only=true", url)
            return [{"prb_id": 55, "result": [{"rtt": 1.0}]}]
        registry = measurements.build_registry(now=now, catalogue=catalogue, result_fetcher=fetcher)
        self.assertEqual([item["measurement_id"] for item in registry["measurements"]], [2, 1])
        self.assertEqual(len(registry["ping_summaries"]), 1)
        self.assertEqual(registry["ping_summaries"][0]["measurement_id"], 1)
        self.assertEqual(registry["ping_summaries"][0]["probe_ids"], [55])
        self.assertEqual(registry["methodology"]["summary_window_hours"], 24)
        self.assertEqual(registry["methodology"]["transformation_version"], "1.0.0")

    def test_registry_records_per_measurement_failure_without_fabricating_summary(self):
        catalogue = [{"id": 7, "type": "ping", "is_public": True, "probes_scheduled": 1}]
        def fail(url, limit):
            raise RuntimeError("upstream unavailable")
        registry = measurements.build_registry(
            now=datetime(2026, 12, 13, tzinfo=timezone.utc),
            catalogue=catalogue, result_fetcher=fail,
        )
        self.assertEqual(registry["ping_summaries"], [])
        self.assertEqual(registry["summary_errors"][0]["measurement_id"], 7)

    def test_write_outputs_produces_json_and_real_csv(self):
        registry = {
            "schema_version": "1.0.0", "generated_at": "2026-12-13T00:00:00+00:00",
            "methodology": {}, "catalogue": {}, "measurements": [{"measurement_id": 9}],
            "ping_summaries": [{
                "measurement_id": 9, "measurement_url": "https://atlas.ripe.net/measurements/9/",
                "window_start": "2026-12-12T00:00:00+00:00", "window_end": "2026-12-13T00:00:00+00:00", "transformation_version": "1.0.0",
                "probe_ids": [1, 2], "probe_count": 2, "result_sample_count": 3,
                "packets_sent": 6, "packets_lost": 1, "packet_loss_percent": 16.6667,
                "rtt_sample_count": 5, "rtt_min_ms": 1, "rtt_mean_ms": 2,
                "rtt_median_ms": 2, "rtt_p95_ms": 3, "rtt_max_ms": 4,
            }], "summary_errors": [],
        }
        with tempfile.TemporaryDirectory() as directory:
            measurements.write_outputs(registry, directory)
            self.assertTrue((Path(directory) / "registry.json").exists())
            self.assertTrue((Path(directory) / "ping-summaries.json").exists())
            with (Path(directory) / "ping-summaries.csv").open(encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["measurement_id"], "9")
            self.assertEqual(rows[0]["probe_ids"], "1;2")
            parsed = json.loads((Path(directory) / "ping-summaries.json").read_text())
            self.assertEqual(parsed["count"], 1)
            self.assertTrue(measurements.validate_outputs(directory))

    def test_validator_accepts_empty_bootstrap_feeds(self):
        registry = {
            "schema_version": "1.0.0", "generated_at": None,
            "methodology": {}, "catalogue": {}, "measurements": [],
            "ping_summaries": [], "summary_errors": [],
        }
        with tempfile.TemporaryDirectory() as directory:
            measurements.write_outputs(registry, directory)
            self.assertTrue(measurements.validate_outputs(directory))

    @patch("collector.measurements.fetch_json")
    def test_catalogue_queries_bounded_ongoing_public_ping_only(self, fetch):
        fetch.return_value = {
            "count": 1200,
            "next": "https://atlas.ripe.net/api/v2/measurements/?page=2",
            "results": [
                {"id": 1, "type": "ping", "is_public": True, "status": {"id": 2, "name": "Ongoing"}},
                {"id": 2, "type": "traceroute", "is_public": True, "status": {"id": 2, "name": "Ongoing"}},
                {"id": 3, "type": "ping", "is_public": True, "status": {"id": 3, "name": "Stopped"}},
                {"id": 4, "type": "ping", "is_public": False, "status": {"id": 2, "name": "Ongoing"}},
            ],
        }
        records, pages, metadata = measurements.fetch_catalogue()
        self.assertEqual([item["id"] for item in records], [1])
        self.assertEqual(pages, 1)
        self.assertTrue(metadata["is_partial"])
        self.assertTrue(metadata["has_more"])
        self.assertEqual(metadata["total_count"], 1200)
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(fetch.call_args.args[0]).query)
        self.assertEqual(query["status"], ["2"])
        self.assertEqual(query["type"], ["ping"])
        self.assertEqual(query["page_size"], ["500"])

    @patch("collector.measurements.fetch_json")
    def test_catalogue_rejects_empty_filtered_response(self, fetch):
        fetch.return_value = {"count": 0, "next": None, "results": []}
        with self.assertRaisesRegex(RuntimeError, "no ongoing public ping"):
            measurements.fetch_catalogue()


    def test_catalogue_preserves_new_ripe_atlas_measurement_statuses(self):
        catalogue = [
            {"id": 10, "type": "ping", "is_public": True, "status": "Denied"},
            {"id": 11, "type": "ping", "is_public": True, "status": "Cancelled"},
            {"id": 12, "type": "ping", "is_public": True, "status": "Ongoing"},
        ]
        registry = measurements.build_registry(
            now=datetime(2026, 12, 13, tzinfo=timezone.utc),
            catalogue=catalogue,
            result_fetcher=lambda url, limit: [],
        )
        statuses = {item["measurement_id"]: item["status"] for item in registry["measurements"]}
        self.assertEqual(statuses, {10: "Denied", 11: "Cancelled", 12: "Ongoing"})
        self.assertEqual(registry["ping_summaries"], [])


if __name__ == "__main__":
    unittest.main()
