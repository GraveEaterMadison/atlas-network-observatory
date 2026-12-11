import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from collector import pipeline


class CollectorTests(unittest.TestCase):
    @patch("collector.pipeline.get_json")
    def test_fetch_probes_normalizes_public_records(self, get_json):
        get_json.return_value = {
            "results": [
                {"id": 101, "is_public": True, "asn_v4": 64500, "country_code": "IN",
                 "latitude": 20.1, "longitude": 78.2, "status": 1, "is_anchor": True},
                {"id": 102, "is_public": False, "asn_v4": 64501, "country_code": "DE"},
            ],
            "next": None,
        }
        records, pages = pipeline.fetch_probes(max_pages=1)
        self.assertEqual(pages, 1)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["id"], 101)
        self.assertEqual(records[0]["country"], "IN")
        self.assertTrue(records[0]["is_anchor"])

    @patch("collector.pipeline.get_json")
    def test_fetch_probes_refuses_truncated_census(self, get_json):
        get_json.return_value = {"results": [{"id": 1, "is_public": True}], "next": "next-page"}
        with self.assertRaisesRegex(RuntimeError, "page limit"):
            pipeline.fetch_probes(max_pages=1)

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
    def test_run_writes_versioned_snapshot_and_digest(self, fetch_asns, fetch_probes):
        fetch_probes.return_value = ([{
            "id": 1, "asn_v4": 64500, "asn_v6": None, "country": "IN",
            "latitude": 20.0, "longitude": 78.0, "status": 1, "is_anchor": False,
            "first_connected": None, "last_connected": None, "firmware_version": None,
            "source_url": "https://atlas.ripe.net/probes/1/"
        }], 1)
        fetch_asns.return_value = ([{
            "asn": 64500, "holder": "Example Network", "announced": True,
            "query_time": "now", "source_url": "https://stat.ripe.net/AS64500"
        }], [])
        with tempfile.TemporaryDirectory() as directory:
            snapshot = pipeline.run(Path(directory))
            self.assertEqual(snapshot["schema_version"], "1.0.0")
            self.assertTrue((Path(directory) / "observatory.json").exists())
            self.assertTrue((Path(directory) / "history.json").exists())
            expected = dict(snapshot)
            digest = expected.pop("sha256")
            canonical = json.dumps(expected, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
            self.assertEqual(digest, hashlib.sha256(canonical).hexdigest())


if __name__ == "__main__":
    unittest.main()
