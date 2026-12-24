"""Publish immutable snapshot archives to GitHub Releases and prune git history."""
from __future__ import annotations

import argparse
import gzip
import json
import subprocess
from pathlib import Path


def _snapshot_metadata(path):
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        snapshot = json.load(handle)
    return snapshot.get("generated_at"), snapshot.get("sha256")


def prune_snapshot_archives(data_dir, retention=120):
    if isinstance(retention, bool) or not isinstance(retention, int) or retention < 1:
        raise ValueError("retention must be a positive integer")
    data_dir = Path(data_dir)
    history = json.loads((data_dir / "history.json").read_text(encoding="utf-8"))
    if not isinstance(history, list) or not history:
        raise ValueError("snapshot history is missing; refusing to prune archives")
    keep = {item.get("sha256") for item in history[-retention:] if isinstance(item, dict)}
    snapshots = data_dir / "snapshots"
    removed = []
    for path in snapshots.glob("*.json.gz"):
        if path.name.removesuffix(".json.gz") not in keep:
            path.unlink()
            removed.append(path.name)
    return removed


def archive_snapshot_assets(data_dir, runner=subprocess.run):
    data_dir = Path(data_dir)
    history_path = data_dir / "history.json"
    history = json.loads(history_path.read_text(encoding="utf-8"))
    generated_by_digest = {
        item.get("sha256"): item.get("generated_at")
        for item in history if isinstance(item, dict)
    }
    release_assets = {}
    uploaded = []
    for path in sorted((data_dir / "snapshots").glob("*.json.gz")):
        digest = path.name.removesuffix(".json.gz")
        generated_at = generated_by_digest.get(digest)
        if not generated_at:
            generated_at, stored_digest = _snapshot_metadata(path)
            if stored_digest != digest:
                raise ValueError(f"snapshot digest does not match filename: {path.name}")
        from datetime import datetime, timezone
        observed = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
        if observed.tzinfo is None:
            raise ValueError(f"snapshot timestamp has no timezone: {path.name}")
        day = observed.astimezone(timezone.utc).strftime("%Y%m%d")
        tag = f"atlas-snapshots-{day}"
        if tag not in release_assets:
            view = runner(
                ["gh", "release", "view", tag, "--json", "assets"],
                capture_output=True, text=True,
            )
            if view.returncode == 0:
                release_assets[tag] = {
                    asset["name"] for asset in json.loads(view.stdout).get("assets", [])
                }
            else:
                runner([
                    "gh", "release", "create", tag,
                    "--title", f"ATLAS snapshot archive {day}",
                    "--notes", "Immutable, compressed public ATLAS source snapshots. "
                               "See the repository data schema and event feed for provenance.",
                ], check=True)
                release_assets[tag] = set()
        if path.name not in release_assets[tag]:
            runner(["gh", "release", "upload", tag, str(path)], check=True)
            release_assets[tag].add(path.name)
            uploaded.append(path.name)
    return uploaded


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--retention", type=int, default=120,
                        help="number of latest changed snapshots retained in git")
    args = parser.parse_args()
    uploaded = archive_snapshot_assets(args.data)
    removed = prune_snapshot_archives(args.data, args.retention)
    print(json.dumps({"release_assets_uploaded": len(uploaded),
                      "git_archives_pruned": len(removed),
                      "git_retention": args.retention}, indent=2))


if __name__ == "__main__":
    main()
