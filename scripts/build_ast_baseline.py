"""Record normalized AST hashes before path-only source moves.

WHAT/WHY: Establish an auditable logic baseline for every Python path in the map.
INPUTS: Current source files and data/PATH_MAP.csv.
OUTPUTS: reports/restructure/python_ast_before.csv.
DEPENDS ON: scripts/check_ast_path_only.py and Python standard library.
USED BY: Temporary-copy and post-move path-only validation.
SAFETY: Reads source only; does not execute/import project modules.
"""
from __future__ import annotations

import csv
import subprocess
from pathlib import Path

from check_ast_path_only import normalized_hash

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    """Write pre-move normalized AST signatures for mapped Python files."""
    with (ROOT / "data" / "PATH_MAP.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    with (ROOT / "reports" / "restructure" / "protected_before.csv").open(encoding="utf-8-sig", newline="") as stream:
        protected = list(csv.DictReader(stream))
    existing_baseline_path = ROOT / "reports" / "restructure" / "python_ast_before.csv"
    existing_baseline = {}
    if existing_baseline_path.exists():
        with existing_baseline_path.open(encoding="utf-8-sig", newline="") as stream:
            existing_baseline = {row["old_path"]: row["normalized_ast_sha256"] for row in csv.DictReader(stream)}
    python_paths = {row["old_path"] for row in rows if Path(row["old_path"]).suffix.lower() == ".py"}
    python_paths.update(row["path"] for row in protected if Path(row["path"]).suffix.lower() == ".py")
    destination = ROOT / "reports" / "restructure" / "python_ast_before.csv"
    with destination.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["old_path", "normalized_ast_sha256"])
        for old in sorted(python_paths):
            expected = existing_baseline.get(old)
            if expected is None:
                source_path = ROOT / old
                if source_path.is_file():
                    source = source_path.read_text(encoding="utf-8-sig")
                else:
                    source = subprocess.check_output(["git", "show", f"5f0c0da:{old}"], cwd=ROOT).decode("utf-8-sig")
                expected = normalized_hash(source, old)
            writer.writerow([old, expected])
    print(f"python_files={len(python_paths)}")
    print(f"baseline={destination.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    main()
