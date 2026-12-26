"""Assemble the complete static website and every published data download."""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from collector.coverage import write_report
from collector.validation import validate_file

DATA_DIRECTORIES = ("snapshots", "deltas", "api", "measurements", "trends")


def write_compact_views(snapshot_path: Path, published: Path):
    """Derive a small first-load file and a probe file from the full snapshot."""
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    if "summary" not in snapshot:
        return
    records = snapshot.get("probe_states") or snapshot.get("probes") or []
    summary = {k: v for k, v in snapshot.items() if k not in ("probes", "probe_states", "routing")}
    probes = {"schema_version": snapshot["schema_version"], "snapshot_sha256": snapshot["sha256"], "probes": records}
    write_report(snapshot, published)
    for name, value in (("summary.json", summary), ("probes.json", probes)):
        if not (published / name).exists():
            (published / name).write_text(json.dumps(value, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")


def assemble_site(repository_root: Path, output_dir: Path) -> Path:
    root = Path(repository_root)
    output = Path(output_dir)
    web = root / "web"
    data = root / "data"
    snapshot = data / "observatory.json"
    history = data / "history.json"
    if not web.is_dir() or not snapshot.is_file() or not history.is_file():
        raise FileNotFoundError("website source, current snapshot, or history file is missing")
    validate_file(snapshot)
    if output.exists():
        shutil.rmtree(output)
    shutil.copytree(web, output)
    published_data = output / "data"
    published_data.mkdir(parents=True, exist_ok=True)
    shutil.copy2(snapshot, published_data / snapshot.name)
    shutil.copy2(history, published_data / history.name)
    for name in ("summary.json", "probes.json"):
        source = data / name
        if source.is_file():
            shutil.copy2(source, published_data / name)
    write_compact_views(snapshot, published_data)
    for name in DATA_DIRECTORIES:
        source = data / name
        if source.is_dir():
            shutil.copytree(source, published_data / name, dirs_exist_ok=True)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("site"))
    args = parser.parse_args()
    output = assemble_site(Path.cwd(), args.output)
    files = sum(1 for path in output.rglob("*") if path.is_file())
    print(f"Assembled {files} site files in {output}")


if __name__ == "__main__":
    main()