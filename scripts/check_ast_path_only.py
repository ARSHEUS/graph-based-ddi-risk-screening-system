"""Compare moved Python modules against their pre-move structure.

WHAT/WHY: Prove source moves changed path literals/import modules only, not logic.
INPUTS: reports/restructure/python_ast_before.csv and data/PATH_MAP.csv.
OUTPUTS: Count of Python modules with an identical normalized AST.
DEPENDS ON: Python standard library and the pre-restructure AST baseline.
USED BY: R2 temporary-copy and R3 real-move gates.
SAFETY: Read-only; string constants and import module paths are normalized.
"""
from __future__ import annotations

import ast
import csv
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "reports" / "restructure" / "python_ast_before.csv"
PATH_MAP = ROOT / "data" / "PATH_MAP.csv"


def normalized_hash(source: str, filename: str) -> str:
    """Hash AST structure after ignoring only literal text and import paths."""
    tree = ast.parse(source, filename=filename)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            node.value = "<PATH_OR_TEXT_LITERAL>"
        elif isinstance(node, ast.ImportFrom):
            node.module = "<IMPORT_MODULE>"
            node.level = 0
        elif isinstance(node, ast.alias):
            node.name = "<IMPORT_NAME>"
            node.asname = "<IMPORT_ALIAS>"
    normalized = ast.dump(tree, include_attributes=False)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def main() -> int:
    """Compare every moved Python file with its pre-move AST signature."""
    baseline = {row["old_path"]: row["normalized_ast_sha256"] for row in csv.DictReader(BASELINE.open(encoding="utf-8-sig", newline=""))}
    path_rows = list(csv.DictReader(PATH_MAP.open(encoding="utf-8-sig", newline="")))
    destinations = {row["old_path"]: row["new_path"] for row in path_rows}
    checked = failures = 0
    for old_path, expected in baseline.items():
        if Path(old_path).suffix.lower() != ".py":
            continue
        checked += 1
        new_path = destinations.get(old_path, old_path)
        target = ROOT / new_path
        try:
            actual = normalized_hash(target.read_text(encoding="utf-8-sig"), new_path)
        except Exception as error:
            failures += 1
            print(f"AST_ERROR {new_path}: {type(error).__name__}: {error}")
            continue
        if actual != expected:
            failures += 1
            print(f"AST_CHANGED {old_path} -> {new_path}")
    print(f"python_files_checked={checked}")
    print(f"ast_matches={checked - failures}")
    print(f"failures={failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
