"""Check frozen dataset contents against the path-mapped pre-change baseline.

WHAT/WHY: Prove Phase 1–9 artifacts retain bytes, except approved code path literals.
INPUTS: reports/restructure/protected_before.csv, PATH_MAP.csv, and AST baseline.
OUTPUTS: Exact-byte, path-literal-only, missing, and changed counts.
DEPENDS ON: check_ast_path_only.normalized_hash and Python standard library.
USED BY: Every restructure gate and final QA report.
SAFETY: Read-only; never rebuilds scientific outputs.
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

from check_ast_path_only import normalized_hash
from check_path_map import sha256

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    """Compare baseline artifacts at their mapped destinations."""
    baseline_path = ROOT / "reports" / "restructure" / "protected_before.csv"
    with baseline_path.open(encoding="utf-8-sig", newline="") as stream:
        baseline = list(csv.DictReader(stream))
    with (ROOT / "data" / "PATH_MAP.csv").open(encoding="utf-8-sig", newline="") as stream:
        path_map = {row["old_path"]: row["new_path"] for row in csv.DictReader(stream)}
    with (ROOT / "reports" / "restructure" / "python_ast_before.csv").open(encoding="utf-8-sig", newline="") as stream:
        ast_before = {row["old_path"]: row["normalized_ast_sha256"] for row in csv.DictReader(stream)}
    exact = path_only = failures = 0
    for row in baseline:
        old = row["path"]
        new = path_map.get(old, old)
        current = ROOT / new
        if not current.is_file():
            failures += 1
            print(f"MISSING {old} -> {new}")
            continue
        actual = sha256(current)
        if actual == row["sha256"]:
            exact += 1
            continue
        if Path(old).suffix.lower() == ".py" and old in ast_before:
            try:
                normalized = normalized_hash(current.read_text(encoding="utf-8-sig"), new)
            except Exception:
                normalized = ""
            if normalized == ast_before[old]:
                path_only += 1
                continue
        failures += 1
        print(f"CONTENT_CHANGED {old} -> {new}")
    print(f"protected_files={len(baseline)}")
    print(f"byte_identical={exact}")
    print(f"python_path_literal_only={path_only}")
    print(f"failures={failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
