"""Extend the path map to the retained graph and benchmark evidence.

WHAT/WHY: Add purpose-based names for Phase 6/7 claim-supporting artifacts while
keeping their original bytes available to the model adapter and reproducibility flow.
INPUTS: Existing data/PATH_MAP.csv, graph/modeling files, and the R1 decision table.
OUTPUTS: Updated path map and C2 decisions with SHA-256 values.
DEPENDS ON: Python standard library only.
USED BY: The second path-only rename batch.
SAFETY: Writes planning metadata only; never moves or changes dataset contents.
"""
from __future__ import annotations

import csv
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP_PATH = ROOT / "data" / "PATH_MAP.csv"
DECISIONS_PATH = ROOT / "reports" / "restructure" / "file_decisions.csv"


def sha256(path: Path) -> str:
    """Hash large model tables in bounded memory."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> None:
    """Add descriptive Phase 6/7 names and record why the artifacts stay local."""
    with MAP_PATH.open(encoding="utf-8-sig", newline="") as stream:
        old_rows = list(csv.DictReader(stream))
    mapped = {row["old_path"]: row for row in old_rows}
    additions = []
    for directory, phase in ((ROOT / "datasets" / "graph", "phase6"),
                             (ROOT / "datasets" / "modeling", "phase7")):
        for source in sorted(directory.glob(f"{phase}_*")):
            if not source.is_file() or source.suffix.lower() == ".pyc":
                continue
            old = source.relative_to(ROOT).as_posix()
            new_name = re.sub(rf"(?i)^{phase}_", "", source.name)
            new = (source.parent / new_name).relative_to(ROOT).as_posix()
            if new in {row["new_path"] for row in mapped.values()}:
                raise SystemExit(f"Destination already mapped: {new}")
            if (ROOT / new).exists():
                raise SystemExit(f"Destination already exists: {new}")
            row = {"old_path": old, "new_path": new, "sha256_before": sha256(source)}
            mapped[old] = row
            additions.append(row)
    if not additions:
        print("new_mappings=0")
    else:
        with MAP_PATH.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=["old_path", "new_path", "sha256_before"], lineterminator="\n")
            writer.writeheader()
            writer.writerows(mapped[key] for key in sorted(mapped))
    with DECISIONS_PATH.open(encoding="utf-8-sig", newline="") as stream:
        decisions = list(csv.DictReader(stream))
        fields = list(decisions[0])
    additions_by_path = {row["old_path"]: row for row in additions}
    for row in decisions:
        mapped_row = additions_by_path.get(row["path"])
        if mapped_row:
            row["decision"] = "RENAME"
            row["proposed_path"] = mapped_row["new_path"]
            row["reason"] = "Purpose-based filename; retained because the Phase 10 model adapter and benchmark evidence consume it."
            row["risk"] = "High"
            row["confirm_item"] = "C2_KEEP: required for claim reproducibility and frozen model regression."
    with DECISIONS_PATH.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(decisions)
    print(f"new_mappings={len(additions)}")
    print(f"total_mappings={len(mapped)}")


if __name__ == "__main__":
    main()
