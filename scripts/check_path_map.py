"""Verify that renamed research tables retain byte-identical content.

WHAT/WHY: Compare path-map SHA-256 values against frozen data destinations.
INPUTS: data/PATH_MAP.csv and the repository root.
OUTPUTS: Per-file PASS/FAIL lines and a nonzero status on any mismatch.
DEPENDS ON: Python standard library only.
USED BY: Temporary-copy and real restructure gates.
SAFETY: Read-only; it never edits, moves, or deletes project files.
"""
from __future__ import annotations

import csv
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP = ROOT / "data" / "PATH_MAP.csv"


def sha256(path: Path) -> str:
    """Hash a file in blocks so large prediction tables need little memory."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    """Verify every mapped destination and reject stale source paths."""
    rows = list(csv.DictReader(MAP.open(encoding="utf-8-sig", newline="")))
    failures = []
    checked = 0
    for row in rows:
        destination = ROOT / row["new_path"]
        source = ROOT / row["old_path"]
        if not destination.is_file():
            failures.append(f"MISSING {row['new_path']}")
            continue
        # Code and documentation must update path literals. Frozen CSV/JSON/DB/PDF
        # outputs remain byte-identical and are the content-protection gate here.
        if destination.suffix.lower() not in {".csv", ".json", ".db", ".pdf", ".tsv"}:
            continue
        checked += 1
        actual = sha256(destination)
        if actual != row["sha256_before"]:
            failures.append(f"HASH_MISMATCH {row['old_path']} -> {row['new_path']}")
        elif source.exists() and source.resolve() != destination.resolve():
            failures.append(f"OLD_PATH_REMAINS {row['old_path']}")
    print(f"mapped_files={len(rows)}")
    print(f"frozen_data_files_checked={checked}")
    print(f"hash_matches={checked - len(failures)}")
    print(f"failures={len(failures)}")
    for failure in failures:
        print(failure)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
