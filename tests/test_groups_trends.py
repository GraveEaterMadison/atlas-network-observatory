import csv
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from collector import measurements, trends

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
STOP = datetime(2026, 1, 2, tzinfo=timezone.utc)


def reply(probe, rtt):
    return {"prb_id": probe, "sent": 2, "rcvd": 2, "result": [{"rtt": rtt}, {"rtt": rtt}]}


class GroupAndQualityTests(unittest.TestCase):
    def test_send_failures_are_not_packet_loss(self):
        failed = {"prb_id": 9, "sent": 0, "rcvd": 0, "result": [{"error": "dns resolution failed"}]}
        summary = measurements.summarize_ping_results(1, [reply(1, 10)] + [failed] * 3, START, STOP)
        self.assertEqual(summary["packet_loss_percent"], 0.0)
        self.assertEqual(summary["results_without_packets"], 3)
        self.assertEqual(summary["send_failures"], {"name resolution": 3})
        self.assertTrue(summary["low_confidence"])

    def test_error_entries_without_counters_are_not_sent_packets(self):
        summary = measurements.summarize_ping_results(1, [{"prb_id": 1, "result": [{"error": "sendto failed"}]}], START, STOP)
        self.assertEqual(summary["packets_sent"], 0)
        self.assertIsNone(summary["packet_loss_percent"])

    def test_groups_weight_probes_equally_and_hide_small_groups(self):
        info = {i: ("AA", 64500, None) for i in range(1, 6)}
        info[6] = ("BB", 64501, None)
        rows = [reply(i, i * 10) for i in range(1, 7)] + [reply(1, 10)] * 20
        groups = measurements.summarize_ping_results(1, rows, START, STOP, info)["groups"]
        self.assertEqual({(g["group_type"], g["group"]) for g in groups}, {("country", "AA"), ("asn", "64500")})
        self.assertEqual(groups[0]["rtt_median_ms"], 30.0)

    def test_trend_upsert_replaces_same_day(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "t.csv"
            for value in (1, 2):
                trends.upsert(path, ("date", "country", "probes"), ("date", "country"),
                              [{"date": "2026-01-01", "country": "AA", "probes": value}])
            with path.open() as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([r["probes"] for r in rows], ["2"])


if __name__ == "__main__":
    unittest.main()