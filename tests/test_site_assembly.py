import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from collector.site import assemble_site


class SiteAssemblyTests(unittest.TestCase):
    def test_deploy_workflow_checks_out_current_main(self):
        workflow = Path(".github/workflows/deploy-site.yml").read_text(encoding="utf-8")
        self.assertIn("      - uses: actions/checkout@v7\\n        with:\\n          ref: main", workflow)

    def test_site_assembly_preserves_all_published_downloads(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "web").mkdir()
            (root / "web" / "index.html").write_text("site")
            (root / "data").mkdir()
            (root / "data" / "observatory.json").write_text("{}")
            (root / "data" / "history.json").write_text("[]")
            (root / "data" / "summary.json").write_text("{}")
            (root / "data" / "probes.json").write_text("{}")
            for name, filename in [
                ("snapshots", "snapshot.json.gz"),
                ("deltas", "2026-12-25T00-00-00Z-delta.json"),
                ("api", "events.json"),
                ("measurements", "registry.json"),
            ]:
                folder = root / "data" / name
                folder.mkdir()
                (folder / filename).write_text(name)
            output = root / "site"
            with patch("collector.site.validate_file"):
                assemble_site(root, output)
            self.assertEqual((output / "index.html").read_text(), "site")
            self.assertEqual((output / "data" / "observatory.json").read_text(), "{}")
            self.assertEqual((output / "data" / "history.json").read_text(), "[]")
            self.assertEqual((output / "data" / "summary.json").read_text(), "{}")
            self.assertEqual((output / "data" / "probes.json").read_text(), "{}")
            for name, filename in [
                ("snapshots", "snapshot.json.gz"),
                ("deltas", "2026-12-25T00-00-00Z-delta.json"),
                ("api", "events.json"),
                ("measurements", "registry.json"),
            ]:
                self.assertTrue((output / "data" / name / filename).is_file())
            self.assertTrue((root / "data" / "measurements" / "registry.json").is_file())


if __name__ == "__main__":
    unittest.main()
