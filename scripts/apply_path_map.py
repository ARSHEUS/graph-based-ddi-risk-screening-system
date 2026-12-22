"""Apply the reviewed path map and update code/documentation references.

WHAT/WHY: Perform the approved structure-only move in a disposable copy first,
then in the project after the dry-run gate succeeds.
INPUTS: data/PATH_MAP.csv and a root directory supplied with --root.
OUTPUTS: Moved files and path-only reference updates in source/documentation text.
DEPENDS ON: Python standard library only.
USED BY: R2 dry-run and R3 restructure batches.
SAFETY: Does not alter scientific CSV/JSON values; refuses missing sources or
occupied destinations and preserves exact bytes for each moved file.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import os
import shutil
import tempfile
import re
from pathlib import Path

TEXT_SUFFIXES = {".py", ".md", ".txt", ".html", ".js", ".mjs", ".css", ".ps1", ".yml", ".yaml", ".toml", ".json"}
SKIP_PARTS = {".git", ".venv", "venv", "node_modules", "__pycache__", "vendor", "tmp"}


def sha256(path: Path) -> str:
    """Hash an already-applied destination to recognize an idempotent move."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_map(root: Path) -> list[dict[str, str]]:
    """Read and validate the path map before any reference or path mutation."""
    with (root / "data" / "PATH_MAP.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    sources = {row["old_path"] for row in rows}
    destinations = [row["new_path"] for row in rows]
    if len(destinations) != len(set(destinations)):
        raise ValueError("The map contains duplicate destinations.")
    for row in rows:
        source = root / row["old_path"]
        target = root / row["new_path"]
        if not source.is_file():
            if target.is_file():
                if target.suffix.lower() in {".csv", ".json", ".db", ".pdf", ".tsv"} and sha256(target) != row["sha256_before"]:
                    raise ValueError(f"Previously moved data differs: {row['new_path']}")
                continue
            raise FileNotFoundError(row["old_path"])
        if target.exists() and row["new_path"] not in sources:
            raise FileExistsError(row["new_path"])
    return rows


def replacements(rows: list[dict[str, str]]) -> list[tuple[str, str]]:
    """Build longest-first literal replacements for paths, names, and modules."""
    pairs: dict[str, str] = {"phase10/": "app/", "phase10\\": "app\\", "phase10.": "app."}
    pairs.update({
        "datasets/identity_v2": "datasets/identity",
        "datasets\\identity_v2": "datasets\\identity",
        "datasets/mechanism_v2": "datasets/mechanism",
        "datasets\\mechanism_v2": "datasets\\mechanism",
        "datasets.xai.gbdirss_rules_v2": "pipeline.mechanism.current_rules",
        "identity_v2": "identity",
        "mechanism_v2": "mechanism",
    })
    for row in rows:
        old, new = row["old_path"], row["new_path"]
        pairs[old] = new
        pairs[old.replace("/", "\\")] = new.replace("/", "\\")
        old_name, new_name = Path(old).name, Path(new).name
        pairs[old_name] = new_name
        if "/" in old:
            old_module = old.rsplit(".", 1)[0].replace("/", ".")
            new_module = new.rsplit(".", 1)[0].replace("/", ".")
            pairs[old_module] = new_module
    return sorted(pairs.items(), key=lambda item: len(item[0]), reverse=True)


def update_references(root: Path, pairs: list[tuple[str, str]]) -> int:
    """Update exact path/name strings in small source and document text files."""
    changed = 0
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        relative = path.relative_to(root)
        if any(part in SKIP_PARTS for part in relative.parts):
            continue
        if relative.as_posix() in {"scripts/apply_path_map.py", "scripts/prepare_path_map.py"}:
            continue
        # Frozen dataset reports remain byte-identical; their historical paths are
        # explained by PATH_MAP instead of being edited in place.
        if relative.parts and relative.parts[0] == "datasets" and path.suffix.lower() != ".py":
            continue
        try:
            if path.stat().st_size > 2_000_000:
                continue
            original = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            continue
        updated = original
        if path.suffix.lower() == ".py":
            for before, after in pairs:
                if "/" in before or "\\" in before or before.endswith(".") or "." in before and before.startswith(("phase", "datasets.")):
                    updated = updated.replace(before, after)
                else:
                    # Replace a standalone filename only inside a quoted literal;
                    # never rewrite Python identifiers that happen to share its stem.
                    pattern = rf"(?P<quote>['\"]){re.escape(before)}(?P=quote)"
                    updated = re.sub(pattern, lambda match: match.group("quote") + after + match.group("quote"), updated)
        else:
            for before, after in pairs:
                updated = updated.replace(before, after)
        if updated != original:
            path.write_text(updated, encoding="utf-8", newline="")
            changed += 1
    return changed


def move_files(root: Path, rows: list[dict[str, str]]) -> None:
    """Move each source through a temporary sibling to prevent ordering collisions."""
    temporary: list[tuple[Path, Path, dict[str, str]]] = []
    for index, row in enumerate(rows):
        source = root / row["old_path"]
        if not source.is_file():
            continue
        temp = source.with_name(f".__pathmap_{index:04d}__.tmp")
        source.replace(temp)
        temporary.append((temp, root / row["new_path"], row))
    for temp, target, row in temporary:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(temp), str(target))
    # Remove only empty directories left behind by the mapped moves.
    for old_dir in sorted({(root / row["old_path"]).parent for row in rows}, key=lambda p: len(p.parts), reverse=True):
        current = old_dir
        while current != root and current.exists():
            try:
                current.rmdir()
            except OSError:
                break
            current = current.parent


def fix_known_imports(root: Path) -> None:
    """Retarget package-relative imports after app and test modules are separated."""
    edits = {
        "app/data_layer.py": {
            "from .identity_v2 import": "from .identity import",
            "from .mechanism_v2 import": "from .mechanism import",
        },
        "app/analysis_service.py": {
            "from .verdicts_v2 import": "from .verdicts import",
            "from pipeline.mechanism.current_rules import": "from pipeline.mechanism.current_rules import",
        },
        "app/data_layer_model.py": {
            '"datasets" / "regimen" / "engine.py"': '"pipeline" / "regimen" / "engine.py"',
            '"datasets" / "xai" / "frozen_xai.py"': '"pipeline" / "mechanism" / "frozen_xai.py"',
        },
        "app/system_interface.py": {
            "from .data_layer import": "from .data_layer_model import",
            "from .analysis_service import": "from .analysis_service_model import",
            "from .api import serve": "from .api_model import serve",
        },
        "app/build_reports.py": {
            "from . import phase10_validation_tests, phase10_integration_tests":
                "from tests import test_input_validation as phase10_validation_tests, test_model_integration as phase10_integration_tests",
            "from .phase10_system_interface import": "from .system_interface import",
        },
        "tests/test_input_validation.py": {
            "from .validation import": "from app.validation import",
        },
        "tests/test_model_integration.py": {
            "from terminal_demo import": "from run_terminal import",
            "from .phase10_system_interface import": "from app.system_interface import",
            "from .data_layer import": "from app.data_layer_model import",
            "from .api import": "from app.api_model import",
        },
        "tests/test_identity.py": {
            "from .identity_v2 import": "from app.identity import",
        },
        "tests/test_mechanism.py": {
            "from .mechanism_v2 import": "from app.mechanism import",
            "from pipeline.mechanism.current_rules import": "from pipeline.mechanism.current_rules import",
        },
        "tests/test_verdicts.py": {
            "from .verdicts_v2 import": "from app.verdicts import",
        },
        "tests/test_evidence_integration.py": {
            "from .analysis_service_v2 import": "from app.analysis_service import",
            "from .data_layer_v2 import": "from app.data_layer import",
            "from .api_v2 import": "from app.api import",
            "from .data_layer import read_csv": "from app.data_layer_model import read_csv",
        },
    }
    for relative, pairs in edits.items():
        path = root / relative
        content = path.read_text(encoding="utf-8-sig")
        for before, after in pairs.items():
            content = content.replace(before, after)
        path.write_text(content, encoding="utf-8", newline="")
    package = root / "tests" / "__init__.py"
    if not package.exists():
        package.write_text('"""Regression and validation suites for GBDIRSS."""\n', encoding="utf-8")


def main() -> int:
    """Apply the path map to an explicitly supplied root or this checkout."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    root = args.root.resolve()
    rows = read_map(root)
    pairs = replacements(rows)
    edits = update_references(root, pairs)
    move_files(root, rows)
    fix_known_imports(root)
    print(f"moved_files={len(rows)}")
    print(f"reference_files_updated={edits}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
