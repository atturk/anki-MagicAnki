#!/usr/bin/env python3
"""
Build script for MagicAnki (.ankiaddon package).
Packages the contents of `src/` directly into the root of `dist/MagicAnki-<version>.ankiaddon`.
"""

from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
DIST_DIR = ROOT_DIR / "dist"

EXCLUDED_NAMES = {"meta.json", ".DS_Store"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo"}
EXCLUDED_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache"}


def should_include(path: Path) -> bool:
    if any(part in EXCLUDED_DIRS for part in path.parts):
        return False
    if path.name in EXCLUDED_NAMES:
        return False
    if path.suffix in EXCLUDED_SUFFIXES:
        return False
    return path.is_file()


def build_package(version_override: str | None = None) -> Path:
    manifest_path = SRC_DIR / "manifest.json"
    manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))

    version = (version_override or manifest_data.get("human_version") or "0.1.0").lstrip("v")
    manifest_data["human_version"] = version

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    out_path = DIST_DIR / f"MagicAnki-{version}.ankiaddon"

    included_files: list[str] = []
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(SRC_DIR.rglob("*")):
            if not should_include(file_path):
                continue
            rel_path = file_path.relative_to(SRC_DIR).as_posix()
            if rel_path == "manifest.json":
                zf.writestr(rel_path, json.dumps(manifest_data, indent=2, ensure_ascii=False) + "\n")
            else:
                zf.write(file_path, arcname=rel_path)
            included_files.append(rel_path)

    print(f"Built {out_path} ({len(included_files)} files):")
    for rel in included_files:
        print(f"  - {rel}")
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build MagicAnki .ankiaddon archive.")
    parser.add_argument(
        "--version",
        default=None,
        help="Override human_version inside the packaged manifest.json",
    )
    args = parser.parse_args()
    build_package(version_override=args.version)


if __name__ == "__main__":
    main()
