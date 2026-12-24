import csv
import io
import unittest

from collector.temporal import build_delta, events_csv
from collector.api import query_events


def snapshot(at, probes, asns=None, routing=None, probe_states=None):
    value = {
        "generated_at": at,
        "sha256": at.replace("-", "").ljust(64, "0")[:64],
        "quality": {"pagination_complete": True},
        "probes": probes,
        "asns": asns or [],
        "routing": routing or [],
    }
    if probe_states is not None:
        value["probe_states"] = probe_states
    return value


class TemporalTests(unittest.TestCase):
    def test_probe_changes_link_both_raw_snapshots(self):
        before = snapshot("2026-12-12T00:00:00+00:00", [
            {"id": 7, "country": "IN", "asn_v4": 64500, "asn_v6": None, "status": 1}
        ])
        after = snapshot("2026-12-13T00:00:00+00:00", [
            {"id": 7, "country": "DE", "asn_v4": 64501, "asn_v6": None, "status": 1},
            {"id": 8, "country": "IN", "asn_v4": 64502, "asn_v6": None, "status": 1},
        ])
        delta = build_delta(before, after, "snapshots/old.json.gz", "snapshots/new.json.gz")
        self.assertEqual(delta["event_count"], 3)
        changed = next(e for e in delta["events"] if e["subject"]["id"] == 7)
        self.assertEqual(changed["event_type"], "source_change")
        self.assertEqual(changed["change"]["country"], {"from": "IN", "to": "DE"})
        self.assertEqual(changed["source_snapshots"]["previous"], "snapshots/old.json.gz")
        self.assertEqual(changed["source_snapshots"]["current"], "snapshots/new.json.gz")
        self.assertEqual(changed["confidence"], "high")
        self.assertIn("matched_probe_records", changed["coverage"])

    def test_snapshot_archives_use_utc_daily_release_assets(self):
        from collector.temporal import snapshot_release_url, update_delta_release_urls
        previous = snapshot("2026-12-24T22:00:00+00:00", [])
        current = snapshot("2026-12-25T01:00:00+00:00", [])
        delta = build_delta(previous, current, "old.json.gz", "new.json.gz")
        updated = update_delta_release_urls(delta)
        expected_previous = snapshot_release_url(previous["generated_at"], previous["sha256"])
        expected_current = snapshot_release_url(current["generated_at"], current["sha256"])
        self.assertIn("/atlas-snapshots-20261224/", expected_previous)
        self.assertIn("/atlas-snapshots-20261225/", expected_current)
        self.assertEqual(updated["previous_snapshot"]["path"], expected_previous)
        self.assertEqual(updated["current_snapshot"]["path"], expected_current)

    def test_absent_probe_is_gap_not_outage(self):
        before = snapshot("2026-12-12T00:00:00+00:00", [
            {"id": 9, "country": "IN", "asn_v4": 64500, "status": 1}
        ])
        after = snapshot("2026-12-13T00:00:00+00:00", [])
        delta = build_delta(before, after, "a.json.gz", "b.json.gz")
        event = next(e for e in delta["events"] if e["subject"].get("id") == 9)
        self.assertEqual(event["event_type"], "observation_gap")
        self.assertIn("not proof", event["explanation"])

    def test_new_probe_state_series_starts_with_coverage_gap_not_mass_additions(self):
        before = snapshot("2026-12-12T00:00:00+00:00", [])
        after = snapshot("2026-12-13T00:00:00+00:00", [], probe_states=[
            {"id": 100, "country": "IN", "asn_v4": 64500, "status": 0}
        ])
        delta = build_delta(before, after, "old.json.gz", "new.json.gz")
        self.assertEqual(len(delta["events"]), 1)
        self.assertEqual(delta["events"][0]["event_type"], "observation_gap")
        self.assertEqual(delta["events"][0]["subject"]["id"], "probe-state-baseline")

    def test_new_routing_series_starts_with_baseline_gap(self):
        before = snapshot("2026-12-12T00:00:00+00:00", [])
        del before["routing"]
        after = snapshot("2026-12-13T00:00:00+00:00", [], routing=[
            {"asn": 64500, "announced_prefixes": ["192.0.2.0/24"], "routing_status": {}}
        ])
        delta = build_delta(before, after, "old.json.gz", "new.json.gz")
        self.assertEqual(len(delta["events"]), 1)
        self.assertEqual(delta["events"][0]["subject"]["id"], "ripestat-routing-baseline")

    def test_connected_to_disconnected_is_a_source_state_change(self):
        before = snapshot("2026-12-12T00:00:00+00:00", [
            {"id": 12, "country": "IN", "asn_v4": 64500, "status": 1}
        ], probe_states=[
            {"id": 12, "country": "IN", "asn_v4": 64500, "status": 1}
        ])
        after = snapshot("2026-12-13T00:00:00+00:00", [], probe_states=[
            {"id": 12, "country": "IN", "asn_v4": 64500, "status": 0}
        ])
        delta = build_delta(before, after, "a.json.gz", "b.json.gz")
        event = next(e for e in delta["events"] if e["subject"]["id"] == 12)
        self.assertEqual(event["event_type"], "source_change")
        self.assertEqual(event["change"]["status"], {"from": 1, "to": 0})

    def test_prefix_changes_are_recorded(self):
        before = snapshot("2026-12-12T00:00:00+00:00", [], routing=[
            {"asn": 64500, "announced_prefixes": ["192.0.2.0/24"], "routing_status": {"x": 1}}
        ])
        after = snapshot("2026-12-13T00:00:00+00:00", [], routing=[
            {"asn": 64500, "announced_prefixes": ["198.51.100.0/24"], "routing_status": {"x": 1}}
        ])
        delta = build_delta(before, after, "a.json.gz", "b.json.gz")
        event = next(e for e in delta["events"] if e["change"].get("kind") == "announced_prefix_set_changed")
        self.assertEqual(event["change"]["added_prefixes"], ["198.51.100.0/24"])
        self.assertEqual(event["change"]["removed_prefixes"], ["192.0.2.0/24"])

    def test_asn_filter_matches_only_exact_asn_subjects_and_probe_asn_changes(self):
        events = [
            {"event_id": "probe-id-collision", "subject": {"type": "probe", "id": 12322},
             "change": {"country": {"from": "IN", "to": "DE"}}},
            {"event_id": "probe-asn-change", "subject": {"type": "probe", "id": 7},
             "change": {"asn_v4": {"from": 12322, "to": 24940}}},
            {"event_id": "asn-record", "subject": {"type": "asn", "id": 12322},
             "change": {"holder": {"from": "A", "to": "B"}}},
        ]
        selected = query_events(events, asn=12322)
        self.assertEqual(
            {event["event_id"] for event in selected},
            {"probe-asn-change", "asn-record"},
        )
        self.assertEqual(
            [event["event_id"] for event in query_events(events, asn=24940)],
            ["probe-asn-change"],
        )
        self.assertEqual(query_events(events, asn=3122), [])

    def test_csv_export_and_query_filters(self):
        events = [{
            "event_id": "abc", "observed_at": "2026-12-13T00:00:00+00:00",
            "event_type": "source_change", "subject": {"type": "probe", "id": 7},
            "change": {"country": {"from": "IN", "to": "DE"}},
            "confidence": "high", "source_snapshots": {"previous": "a", "current": "b"},
            "explanation": "changed",
        }]
        result = query_events(events, event_type="source_change", probe_id=7)
        self.assertEqual(len(result), 1)
        parsed = list(csv.DictReader(io.StringIO(events_csv(result))))
        self.assertEqual(parsed[0]["subject_id"], "7")
        self.assertEqual(parsed[0]["source_previous"], "a")


if __name__ == "__main__":
    unittest.main()
