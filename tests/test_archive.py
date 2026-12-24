import gzip
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from collector.archive import archive_snapshot_assets, prune_snapshot_archives


class SnapshotArchiveTests(unittest.TestCase):
    def test_release_upload_creates_daily_release_and_uploads_assets_once(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            snapshots = data / "snapshots"
            snapshots.mkdir()
            entries = []
            for digest, generated in [
                ("a" * 64, "2026-12-24T01:00:00+00:00"),
                ("b" * 64, "2026-12-25T07:00:00+00:00"),
            ]:
                path = snapshots / (digest + ".json.gz")
                with gzip.open(path, "wt", encoding="utf-8") as handle:
                    json.dump({"sha256": digest, "generated_at": generated}, handle)
                entries.append({"sha256": digest, "generated_at": generated})
            (data / "history.json").write_text(json.dumps(entries))
            runner = Mock(side_effect=[
                SimpleNamespace(returncode=0, stdout='{"assets":[{"name":"' + "a" * 64 + '.json.gz"}]}'),
                SimpleNamespace(returncode=1, stdout=""),
                SimpleNamespace(returncode=0, stdout=""),
                SimpleNamespace(returncode=0, stdout=""),
            ])
            uploaded = archive_snapshot_assets(data, runner=runner)
            self.assertEqual(uploaded, ["b" * 64 + ".json.gz"])
            commands = [call.args[0] for call in runner.call_args_list]
            self.assertTrue(any(command[:3] == ["gh", "release", "create"] for command in commands))
            self.assertTrue(any(command[:3] == ["gh", "release", "upload"] for command in commands))

    def test_git_retention_keeps_only_latest_history_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            snapshots = data / "snapshots"
            snapshots.mkdir()
            digests = ["a" * 64, "b" * 64, "c" * 64]
            for digest in digests:
                (snapshots / (digest + ".json.gz")).write_bytes(b"archive")
            history = [{"sha256": digest} for digest in digests]
            (data / "history.json").write_text(json.dumps(history))
            removed = prune_snapshot_archives(data, retention=2)
            self.assertEqual(removed, [digests[0] + ".json.gz"])
            self.assertFalse((snapshots / (digests[0] + ".json.gz")).exists())
            self.assertTrue((snapshots / (digests[1] + ".json.gz")).exists())
            self.assertTrue((snapshots / (digests[2] + ".json.gz")).exists())


if __name__ == "__main__":
    unittest.main()
