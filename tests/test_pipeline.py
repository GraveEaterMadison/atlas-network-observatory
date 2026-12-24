import hashlib
import json
import tempfile
from datetime import datetime
import unittest
from pathlib import Path
from unittest.mock import patch

from collector import pipeline, validation


class CollectorTests(unittest.TestCase):
    @patch("collector.pipeline.get_json")
    def test_fetch_probes_normalizes_public_records(self, get_json):
        get_json.return_value = {
            "results": [
                {"id": 101, "is_public": True, "asn_v4": 64500, "country_code": "IN",
                 "geometry": {"type": "Point", "coordinates": [78.2, 20.1]}, "status": 1, "is_anchor": True},
                {"id": 102, "is_public": False, "asn_v4": 64501, "country_code": "DE"},
                {"id": 103, "asn_v4": 64502, "country_code": "US"},
                {"id": 101, "is_public": True, "asn_v4": 64500, "country_code": "US",
                 "geometry": {"type": "Point", "coordinates": [79.0, 21.0]}, "status": 1, "is_anchor": True},
            ],
            "next": None,
        }
        records, pages, duplicates = pipeline.fetch_probes(max_pages=1)
        self.assertEqual(pages, 1)
        self.assertEqual(duplicates, 1)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["id"], 101)
        self.assertEqual(records[0]["country"], "US")
        self.assertTrue(records[0]["is_anchor"])

    @patch("collector.pipeline.get_json")
    def test_fetch_probes_reads_geojson_coordinates_as_longitude_latitude(self, get_json):
        get_json.return_value = {
            "results": [{
                "id": 201, "is_public": True,
                "geometry": {"type": "Point", "coordinates": [88.36, 22.57]},
                "status": {"id": 1, "name": "Connected", "since": "2026-12-24T00:00:00Z"}
            }],
            "next": None,
        }
        records, _, _ = pipeline.fetch_probes(max_pages=1)
        self.assertEqual(records[0]["longitude"], 88.36)
        self.assertEqual(records[0]["latitude"], 22.57)
        self.assertEqual(records[0]["status"]["id"], 1)

    @patch("collector.pipeline.get_json")
    def test_fetch_probes_skips_non_integer_or_non_positive_ids(self, get_json):
        get_json.return_value = {
            "results": [
                {"id": True, "is_public": True, "country_code": "IN"},
                {"id": 1.9, "is_public": True, "country_code": "IN"},
                {"id": "2", "is_public": True, "country_code": "IN"},
                {"id": 0, "is_public": True, "country_code": "IN"},
                {"id": -1, "is_public": True, "country_code": "IN"},
                {"id": 3, "is_public": True, "country_code": "IN"},
            ],
            "next": None,
        }
        records, pages, duplicates = pipeline.fetch_probes(max_pages=1)
        self.assertEqual(pages, 1)
        self.assertEqual(duplicates, 0)
        self.assertEqual([record["id"] for record in records], [3])

    @patch("collector.pipeline.get_json")
    def test_fetch_probes_accepts_more_than_one_hundred_pages(self, get_json):
        page_count = 101
        get_json.side_effect = [
            {
                "results": [{"id": page, "is_public": True, "status": 0}],
                "next": "next-page" if page < page_count else None,
            }
            for page in range(1, page_count + 1)
        ]
        records, pages, duplicates = pipeline.fetch_probes(
            max_pages=page_count, connected_only=False
        )
        self.assertEqual(pages, page_count)
        self.assertEqual(duplicates, 0)
        self.assertEqual(len(records), page_count)
        self.assertEqual([record["id"] for record in records], list(range(1, page_count + 1)))

    @patch("collector.pipeline.get_json")
    def test_fetch_probes_default_page_limit_covers_large_inventory(self, get_json):
        page_count = 31
        get_json.side_effect = [
            {"results": [{"id": page, "is_public": True, "status": 1}],
             "next": "next-page" if page < page_count else None}
            for page in range(1, page_count + 1)
        ]
        records, pages, duplicates = pipeline.fetch_probes()
        self.assertEqual(pages, page_count)
        self.assertEqual(duplicates, 0)
        self.assertEqual(len(records), page_count)

    @patch("collector.pipeline.get_json")
    def test_fetch_probes_refuses_truncated_census(self, get_json):
        get_json.return_value = {"results": [{"id": 1, "is_public": True}], "next": "next-page"}
        with self.assertRaisesRegex(RuntimeError, "page limit"):
            pipeline.fetch_probes(max_pages=1)

    def test_delta_filename_sorts_by_full_utc_timestamp(self):
        name = pipeline.delta_filename("2026-12-25T01:02:03+05:30", "abcdef1234567890")
        self.assertEqual(name, "20261224T193203000000Z-abcdef123456.json")
        with self.assertRaisesRegex(ValueError, "timezone"):
            pipeline.delta_filename("2026-12-25T01:02:03", "abcdef123456")

    def test_ranked_asn_selection_preserves_probe_representation_order(self):
        ranked = [12322, 24940, 16276] + list(range(1, 51))
        selected = pipeline._ranked_asns(ranked)
        self.assertEqual(selected[:3], [12322, 24940, 16276])
        self.assertEqual(len(selected), 50)
        self.assertNotIn(50, selected)
        self.assertEqual(pipeline._ranked_asns([12322, 12322, True, 0, -1]), [12322])

    @patch("collector.pipeline.get_json")
    def test_fetch_asns_reports_upstream_errors_when_all_fail(self, get_json):
        get_json.side_effect = RuntimeError("RIPEstat upstream unavailable")
        with self.assertRaisesRegex(
            RuntimeError,
            r"no usable ASN records: AS64500: RIPEstat upstream unavailable",
        ):
            pipeline.fetch_asns([64500])

    @patch("collector.pipeline.get_json")
    def test_fetch_asns_bounds_diagnostics_when_many_requests_fail(self, get_json):
        get_json.side_effect = RuntimeError("x" * 500)
        with self.assertRaises(RuntimeError) as raised:
            pipeline.fetch_asns([64500, 64501, 64502, 64503, 64504, 64505, 64506])

        message = str(raised.exception)
        self.assertIn("and 2 more ASN failures", message)
        self.assertEqual(message.count("AS645"), 5)
        self.assertLessEqual(len(message), 5 * 300 + 100)

    @patch("collector.pipeline.get_json")
    def test_fetch_asns_uses_source_metadata(self, get_json):
        def response(url):
            if "AS64500" in url:
                return {"data": {"holder": "Example Network", "announced": True}, "time": "now"}
            return {"data": {"holder": "Other Network", "announced": False}, "time": "now"}
        get_json.side_effect = response
        records, errors = pipeline.fetch_asns([64500, 64501])
        self.assertEqual(len(records), 2)
        self.assertEqual(errors, [])
        self.assertEqual(records[0]["asn"], 64500)
        self.assertEqual(records[0]["holder"], "Example Network")

    @patch("collector.pipeline.fetch_probes")
    @patch("collector.pipeline.fetch_asns")
    @patch("collector.pipeline.fetch_routing")
    def test_run_writes_versioned_snapshot_and_digest(self, fetch_routing, fetch_asns, fetch_probes):
        fetch_probes.return_value = ([{
            "id": 1, "asn_v4": 64500, "asn_v6": None, "country": "IN",
            "latitude": 20.0, "longitude": 78.0, "status": 1, "is_anchor": False,
            "first_connected": None, "last_connected": None, "firmware_version": None,
            "source_url": "https://atlas.ripe.net/probes/1/"
        }], 1, 0)
        fetch_asns.return_value = ([{
            "asn": 64500, "holder": "Example Network", "announced": True,
            "query_time": "now", "source_url": "https://stat.ripe.net/AS64500"
        }], [])
        fetch_routing.return_value = ([{
            "asn": 64500, "announced_prefixes": ["192.0.2.0/24"],
            "routing_status": {}, "query_time": "now", "sources": {
                "routing_status": "https://stat.ripe.net/data/routing-status/data.json?resource=AS64500",
                "announced_prefixes": "https://stat.ripe.net/data/announced-prefixes/data.json?resource=AS64500"
            }, "response_versions": {}
        }], [])
        with tempfile.TemporaryDirectory() as directory:
            snapshot = pipeline.run(Path(directory))
            self.assertEqual(snapshot["schema_version"], "1.0.0")
            self.assertTrue((Path(directory) / "observatory.json").exists())
            self.assertTrue((Path(directory) / "history.json").exists())
            self.assertEqual(len(list((Path(directory) / "snapshots").glob("*.json.gz"))), 1)
            expected = dict(snapshot)
            digest = expected.pop("sha256")
            canonical = json.dumps(expected, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
            self.assertEqual(digest, hashlib.sha256(canonical).hexdigest())
            self.assertTrue(validation.validate_snapshot(snapshot))

    def test_snapshot_freshness_rejects_stale_and_future_data(self):
        now = datetime.fromisoformat("2026-12-25T12:00:00+00:00")
        fresh = {"generated_at": "2026-12-25T00:00:00+00:00"}
        self.assertEqual(validation.validate_freshness(fresh, 18, now=now), 12)
        stale = {"generated_at": "2026-12-24T17:59:00+00:00"}
        with self.assertRaisesRegex(ValueError, "Snapshot is stale"):
            validation.validate_freshness(stale, 18, now=now)
        future = {"generated_at": "2026-12-25T14:00:00+00:00"}
        with self.assertRaisesRegex(ValueError, "future"):
            validation.validate_freshness(future, 18, now=now)

    def test_validator_rejects_nearly_all_missing_geometry(self):
        snapshot = self._valid_snapshot()
        snapshot["probes"][0]["latitude"] = None
        snapshot["probes"][0]["longitude"] = None
        snapshot["quality"]["coordinate_geometry_requested"] = True
        core = {key: value for key, value in snapshot.items() if key != "sha256"}
        snapshot["sha256"] = hashlib.sha256(
            json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        ).hexdigest()
        with self.assertRaisesRegex(ValueError, "Coordinate coverage is unexpectedly low"):
            validation.validate_snapshot(snapshot)

    def test_validator_rejects_tampered_digest(self):
        snapshot = self._valid_snapshot()
        snapshot["summary"]["probe_count"] = 2
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            validation.validate_snapshot(snapshot)

    def test_validator_rejects_inconsistent_summary_even_when_resealed(self):
        snapshot = self._valid_snapshot()
        snapshot["summary"]["probe_count"] = 2
        core = {key: value for key, value in snapshot.items() if key != "sha256"}
        snapshot["sha256"] = hashlib.sha256(
            json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        ).hexdigest()
        with self.assertRaisesRegex(ValueError, "probe_count"):
            validation.validate_snapshot(snapshot)

    def test_validator_accepts_legacy_snapshot_until_next_refresh(self):
        snapshot = self._valid_snapshot()
        quality = snapshot["quality"]
        quality.pop("pagination_complete")
        quality.pop("census_is_snapshot_consistent")
        quality.pop("duplicate_probe_records")
        quality["is_complete_probe_census"] = True
        snapshot["probes"].append(dict(snapshot["probes"][0]))
        snapshot["summary"]["probe_count"] = 2
        snapshot["summary"]["countries"] = [{"code": "IN", "probes": 2}]
        snapshot["summary"]["asns"] = [{"asn": 64500, "probes": 2}]
        core = {key: value for key, value in snapshot.items() if key != "sha256"}
        snapshot["sha256"] = hashlib.sha256(
            json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        ).hexdigest()
        self.assertTrue(validation.validate_snapshot(snapshot))

    @staticmethod
    def _valid_snapshot():
        core = {
            "schema_version": "1.0.0",
            "generated_at": "2026-12-12T00:00:00+00:00",
            "sources": {
                "ripe_atlas": {"collected_at": "2026-12-12T00:00:00+00:00", "url": "https://atlas.ripe.net/api/v2/probes/", "pages_read": 1},
                "ripestat": {"collected_at": "2026-12-12T00:00:00+00:00", "url": "https://stat.ripe.net/data/as-overview/data.json", "records": 1},
            },
            "summary": {
                "probe_count": 1, "anchor_count": 0, "country_count": 1,
                "countries": [{"code": "IN", "probes": 1}],
                "asns": [{"asn": 64500, "probes": 1}],
            },
            "probes": [{
                "id": 1, "asn_v4": 64500, "asn_v6": None, "country": "IN",
                "latitude": 20.0, "longitude": 78.0, "status": 1, "is_anchor": False,
                "first_connected": None, "last_connected": None, "firmware_version": None,
                "source_url": "https://atlas.ripe.net/probes/1/",
            }],
            "asns": [{
                "asn": 64500, "holder": "Example Network", "announced": True,
                "query_time": "2026-12-12T00:00:00+00:00",
                "source_url": "https://stat.ripe.net/AS64500",
            }],
            "quality": {
                "pagination_complete": True, "census_is_snapshot_consistent": False,
                "duplicate_probe_records": 0, "public_records_only": True,
                "coordinates_are_source_obfuscated": True, "ripestat_partial_errors": [],
            },
        }
        digest = hashlib.sha256(
            json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        ).hexdigest()
        return {**core, "sha256": digest}

    def test_ripestat_rejects_application_error_inside_http_success(self):
        payload = {
            "status": "error", "status_code": 200,
            "message": "resource not found", "data": {},
        }
        with self.assertRaisesRegex(RuntimeError, "status='error'"):
            pipeline.ripestat_data(payload, "as-overview")

    def test_ripestat_accepts_version_qualified_supported_status(self):
        payload = {
            "status": "ok", "status_code": 200,
            "data_call_status": "supported - based on 2.1",
            "version": "2.1", "data": {"holder": "Example"},
        }
        self.assertEqual(
            pipeline.ripestat_data(payload, "as-overview"),
            {"holder": "Example"},
        )

    def test_ripestat_rejects_malformed_version_qualified_supported_status(self):
        for lifecycle in ("supported - based on unknown", "supported - based on 2.1 beta"):
            with self.subTest(lifecycle=lifecycle):
                payload = {
                    "status": "ok", "status_code": 200,
                    "data_call_status": lifecycle, "data": {"holder": "Example"},
                }
                with self.assertRaisesRegex(RuntimeError, "data_call_status"):
                    pipeline.ripestat_data(payload, "as-overview")

    def test_ripestat_rejects_non_supported_endpoint_lifecycle(self):
        for lifecycle in ("deprecated", "development", "unsupported"):
            with self.subTest(lifecycle=lifecycle):
                payload = {
                    "status": "ok", "status_code": 200,
                    "data_call_status": lifecycle, "data": {"holder": "Example"},
                }
                with self.assertRaisesRegex(RuntimeError, "data_call_status"):
                    pipeline.ripestat_data(payload, "as-overview")

    def test_ripestat_rejects_invalid_status_code_and_missing_data(self):
        with self.assertRaisesRegex(RuntimeError, "status_code"):
            pipeline.ripestat_data({"status": "ok", "status_code": 503, "data": {}}, "routing-status")
        with self.assertRaisesRegex(RuntimeError, "data field"):
            pipeline.ripestat_data({"status": "ok", "data": None}, "announced-prefixes")

    def test_ripestat_accepts_supported_envelope_and_legacy_envelope(self):
        self.assertEqual(
            pipeline.ripestat_data({
                "status": "ok", "status_code": 200, "data_call_status": "supported",
                "version": "1.2", "cached": True, "data": {"holder": "Example"},
            }, "as-overview"),
            {"holder": "Example"},
        )
        self.assertEqual(pipeline.ripestat_data({"data": {"holder": None}}, "as-overview"), {"holder": None})


if __name__ == "__main__":
    unittest.main()
