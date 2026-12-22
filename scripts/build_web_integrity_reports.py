"""Compare frozen Phase 1-9 artifact hashes with the pre-v2 Phase 10 integrity record."""
from __future__ import annotations

import csv
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "app/source_integrity.csv"
OUT = ROOT / "reports"
PROTECTED = ("datasets/audit", "datasets/ddinter2.0", "datasets/drugbank", "datasets/integrated",
             "datasets/graph", "datasets/modeling", "datasets/regimen", "datasets/rxnorm", "datasets/xai")


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def main():
    """Record the full protected-tree comparison and hashes of new v2 artifacts."""
    baseline = {}
    with BASELINE.open("r", encoding="utf-8-sig", newline="") as stream:
        baseline = {r["artifact"]: r["sha256"] for r in csv.DictReader(stream)}
    protected = []
    current_paths = set()
    for folder in PROTECTED:
        for path in sorted((ROOT / folder).rglob("*")):
            if path.is_file() and not any(x in path.parts for x in ("__pycache__",)):
                rel = path.relative_to(ROOT).as_posix()
                current_paths.add(rel)
                digest = sha(path)
                old = baseline.get(rel, "")
                status = "UNCHANGED" if old and old == digest else "NEW_V2_ARTIFACT" if not old else "CHANGED"
                protected.append({"artifact": rel, "sha256_before_v2": old, "sha256_after_v2": digest, "status": status})
    for rel, old in baseline.items():
        if rel not in current_paths:
            protected.append({"artifact": rel, "sha256_before_v2": old, "sha256_after_v2": "", "status": "MISSING"})
    integrity = OUT / "web_source_integrity.csv"
    with integrity.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(protected[0]), lineterminator="\n")
        writer.writeheader(); writer.writerows(protected)
    v2_paths = [ROOT / "phase10" / name for name in ("identity.py", "mechanism.py", "analysis_service_model.py", "api_model.py", "data_layer_model.py", "verdicts.py", "test_identity.py", "test_mechanism.py", "test_verdicts.py", "test_evidence_integration.py")]
    v2_paths += [ROOT / "datasets/identity" / n for n in ("identity_lookup.csv", "identity_suggestions.csv", "identity_fda_test_results.csv", "identity_legacy_unresolved_review.csv", "identity_summary.csv", "identity_report.md", "identity_build_manifest.csv")]
    v2_paths += [ROOT / "datasets/mechanism" / n for n in ("drug_enzyme_role.csv", "drug_transporter_role.csv", "drug_target_action.csv", "drug_atc.csv", "drug_category.csv", "conflicts.csv", "unresolved_fda_identities.csv", "mechanism_report.md")]
    v2_paths += [ROOT / "pipeline/mechanism/current_rules.py"]
    v2_paths += [ROOT / n for n in ("run_web.py", "README.md", "datasets/external/SOURCES.md", "datasets/external/source_manifest.csv", "frontend/index.html", "frontend/styles.css", "frontend/app.js", "frontend/ui_logic.mjs", "frontend/ui_logic.test.mjs", "frontend/vendor/cytoscape.min.js", "frontend/vendor/CYTOSCAPE-LICENSE.txt", "tests/data/name_list.csv", "tests/gold/gold_pairs.csv", "tests/gold/predictions_template.csv", "docs/API_EXAMPLES.md", "docs/ARCHITECTURE.md", "docs/DATA_ACQUISITION.md", "docs/DOSSIER_DELTA.md", "docs/CLEANUP_PROPOSAL.md", "docs/UI_CHECKLIST.md", "reports/web_performance.csv", "reports/web_source_integrity.csv", "scripts/build_name_list_from_fda.py", "scripts/build_identity.py", "scripts/verify_sources.py", "scripts/build_mechanism.py", "scripts/build_gold_candidates.py", "scripts/evaluate_gold.py", "scripts/measure_web_performance.py", "scripts/build_web_integrity_reports.py")]
    manifest = []
    for path in v2_paths:
        if path.is_file():
            manifest.append({"artifact": path.relative_to(ROOT).as_posix(), "sha256": sha(path), "bytes": path.stat().st_size})
    with (OUT / "web_build_manifest.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["artifact", "sha256", "bytes"], lineterminator="\n")
        writer.writeheader(); writer.writerows(manifest)
    changed = [r for r in protected if r["status"] in ("CHANGED", "MISSING")]
    additions = [r for r in protected if r["status"] == "NEW_V2_ARTIFACT"]
    matched = sum(1 for r in protected if r["status"] == "UNCHANGED")
    print(f"Protected paths: {len(protected)}; unchanged against saved Phase 10 baseline: {matched}; changed/missing: {len(changed)}")
    print(f"New v2 modules in protected folders: {len(additions)}")
    for row in changed + additions:
        print(f"{row['status']}: {row['artifact']}")
    print(f"V2 manifest entries: {len(manifest)}")
    if any(r["status"] in ("CHANGED", "MISSING") for r in protected):
        raise SystemExit("Protected scientific artifacts changed during v2 implementation.")


if __name__ == "__main__":
    main()
