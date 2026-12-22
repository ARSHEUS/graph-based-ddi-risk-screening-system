"""Build a concise, generated purpose map for filenames containing 'phase'."""
from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "reports" / "final_filename_mapping.csv"
SKIP = {".git", ".venv", "venv", "node_modules", "__pycache__", "tmp"}


def purpose(path: Path) -> str:
    """Summarize likely artifact purpose from its phase and filename tokens."""
    name = path.name.casefold()
    if "phase10" in name or "phase10" in str(path).casefold():
        return "Phase 10 application integration, validation, tests, or reports."
    if "phase9" in name or "phase9" in str(path).casefold():
        return "Phase 9 mechanistic explanation, XAI evidence, or audit artifact."
    if "phase8" in name or "phase8" in str(path).casefold():
        return "Phase 8 regimen-level pair aggregation, summaries, or regression data."
    if "phase7" in name or "phase7" in str(path).casefold():
        return "Phase 7 model benchmark, persisted predictions, or evaluation artifact."
    if "phase6" in name or "phase6" in str(path).casefold():
        return "Phase 6 leakage-controlled graph construction, features, or splits."
    if "phase5" in name or "phase5" in str(path).casefold():
        return "Phase 5 integrated DDI evidence, canonical pairs, or provenance."
    if "phase4" in name or "phase4" in str(path).casefold():
        return "Phase 4 identity resolution, source mapping, or identity audit."
    if "phase3" in name or "phase3" in str(path).casefold():
        return "Phase 3 identity review, verification, or adjudication artifact."
    if "phase2" in name or "phase2" in str(path).casefold():
        return "Phase 2 candidate drug identity/crosswalk preparation artifact."
    if "phase1" in name or "phase1" in str(path).casefold():
        return "Phase 1 initial source inventory, dataset preparation, or audit artifact."
    return "Phase-indexed supporting artifact; inspect its source or report for exact role."


def build_rows() -> list[dict[str, str]]:
    """Return one purpose row per current repository file with a phase name."""
    rows = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or any(part in SKIP for part in path.relative_to(ROOT).parts):
            continue
        relative = path.relative_to(ROOT).as_posix()
        if "phase" not in relative.casefold():
            continue
        rows.append({"existing_path": relative, "new_path": "unchanged", "decision": "retained",
                     "reason": "Phase and artifact identifiers preserve source lineage, imports, and reproducibility references.",
                     "purpose": purpose(path)})
    return rows


def main() -> None:
    """Write one row per existing repository file whose path includes 'phase'."""
    rows = build_rows()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["existing_path", "new_path", "decision", "reason", "purpose"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"Mapped {len(rows)} phase-named files to {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
