"""Assemble the complete static website and every published data download."""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from collector.validation import validate_file

DATA_DIRECTORIES = ("snapshots", "deltas", "api", "measurements")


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
