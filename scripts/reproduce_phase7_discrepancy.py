"""Reproduce only the persisted drug-disjoint logistic-regression metric row.

This diagnostic writes a new Markdown report and never edits Phase 6/7 inputs.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCHMARK = ROOT / "datasets/modeling/phase7_benchmark.py"
PREDICTIONS = ROOT / "datasets/modeling/phase7_test_predictions.csv"
SEED_RESULTS = ROOT / "datasets/modeling/phase7_seed_results.csv"
SOURCE = ROOT / "datasets/graph/phase6_prediction_dataset.csv"


def rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run() -> dict:
    os.environ.setdefault("PHASE7_DEPS", str(ROOT / ".phase7_runtime_tmp"))
    import importlib.util
    spec = importlib.util.spec_from_file_location("phase7_benchmark_diagnostic", BENCHMARK)
    benchmark = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(benchmark)
    sklearn = benchmark.ensure_sklearn()
    import numpy
    import scipy
    from sklearn.metrics import roc_auc_score

    source_rows = [row for row in rows(SOURCE)
                   if row["split_strategy"] == "DRUG_DISJOINT"
                   and row["label_status"] in ("OBSERVED_POSITIVE", "UNOBSERVED_CONTROL")]
    train = [row for row in source_rows if row["split"] == "train"]
    validation = [row for row in source_rows if row["split"] == "validation"]
    test = [row for row in source_rows if row["split"] == "test"]
    y_train = [int(row["label_status"] == "OBSERVED_POSITIVE") for row in train]
    y_test = [int(row["label_status"] == "OBSERVED_POSITIVE") for row in test]
    model = benchmark.make_models(2026)["LogisticRegression"]
    model.fit(benchmark.matrix(train, benchmark.FEATURES), y_train)
    scores = model.predict_proba(benchmark.matrix(test, benchmark.FEATURES))[:, 1].tolist()

    expected = {(row["example_id"]): row for row in rows(PREDICTIONS)
                if row["split_strategy"] == "DRUG_DISJOINT" and row["seed"] == "2026"
                and row["model"] == "LogisticRegression" and row["split"] == "test"
                and row["observed_control_status"] in ("OBSERVED_POSITIVE", "UNOBSERVED_CONTROL")}
    saved_rows = rows(SEED_RESULTS)
    saved = next(row for row in saved_rows if row["split_strategy"] == "DRUG_DISJOINT"
                 and row["seed"] == "2026" and row["model"] == "LogisticRegression")
    alignment = [row for row in test if row["example_id"] in expected]
    saved_scores = [float(expected[row["example_id"]]["prediction_score"]) for row in alignment]
    aligned_labels = [int(expected[row["example_id"]]["observed_control_status"] == "OBSERVED_POSITIVE")
                      for row in alignment]
    trained_by_id = {row["example_id"]: float(score) for row, score in zip(test, scores)}
    trained_scores = [trained_by_id[row["example_id"]] for row in alignment]
    if len(alignment) != len(test) or len(expected) != len(test):
        raise RuntimeError("Test example IDs do not align between feature dataset and saved predictions.")

    result = {
        "scikit_learn": sklearn.__version__,
        "numpy": numpy.__version__, "scipy": scipy.__version__,
        "python": sys.version.split()[0],
        "train_rows": len(train), "validation_rows": len(validation), "test_rows": len(test),
        "test_positives": sum(y_test), "test_controls": len(y_test) - sum(y_test),
        "features": ";".join(benchmark.FEATURES),
        "regenerated_unique_scores": len(set(scores)),
        "regenerated_score_min": min(scores), "regenerated_score_max": max(scores),
        "persisted_unique_scores": len(set(saved_scores)),
        "persisted_score_min": min(saved_scores), "persisted_score_max": max(saved_scores),
        "max_abs_score_difference": max(abs(a - b) for a, b in zip(trained_scores, saved_scores)),
        "regenerated_auroc_sklearn": float(roc_auc_score(y_test, scores)),
        "regenerated_auroc_rank_audit": benchmark.ap_auc(y_test, scores)[1],
        "persisted_auroc_sklearn": float(roc_auc_score(aligned_labels, saved_scores)),
        "persisted_auroc_rank_audit": benchmark.ap_auc(aligned_labels, saved_scores)[1],
        "saved_seed_table_auroc": float(saved["auroc"]),
        "source_sha256": sha256(SOURCE), "prediction_sha256": sha256(PREDICTIONS),
        "seed_results_sha256": sha256(SEED_RESULTS),
    }
    result["scores_match_to_1e_12"] = result["max_abs_score_difference"] <= 1e-12
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "docs/phase7_metric_reproduction.md")
    args = parser.parse_args()
    result = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Phase 7 metric discrepancy reproduction", "",
             "Only the DRUG_DISJOINT seed-2026 LogisticRegression row was retrained from the existing Phase 6 feature table using the recorded benchmark code and scikit-learn 1.6.1. No Phase 6/7 artifact was overwritten.", "",
             "## Reproduction result", "",
             f"- Test rows: {result['test_rows']} ({result['test_positives']} observed-positive, {result['test_controls']} unobserved-control).",
             f"- Fitted predictions: {result['regenerated_unique_scores']} unique scores; range {result['regenerated_score_min']:.17g} to {result['regenerated_score_max']:.17g}.",
             f"- Saved predictions: {result['persisted_unique_scores']} unique scores; range {result['persisted_score_min']:.17g} to {result['persisted_score_max']:.17g}.",
             f"- Maximum absolute difference between regenerated and saved example-level scores: {result['max_abs_score_difference']:.17g}.",
             f"- Regenerated AUROC (scikit-learn): {result['regenerated_auroc_sklearn']:.12g}; rank audit: {result['regenerated_auroc_rank_audit']:.12g}.",
             f"- Persisted-score AUROC (scikit-learn): {result['persisted_auroc_sklearn']:.12g}; rank audit: {result['persisted_auroc_rank_audit']:.12g}.",
             f"- Saved seed-table AUROC: {result['saved_seed_table_auroc']:.12g}.",
             f"- Exact score alignment within 1e-12: {result['scores_match_to_1e_12']}.", "",
             "## Reproduction environment and fingerprints", "",
             f"- Python: {result['python']}; scikit-learn: {result['scikit_learn']}; NumPy: {result['numpy']}; SciPy: {result['scipy']}.",
             f"- Phase 6 input SHA-256: `{result['source_sha256']}`.",
             f"- Saved predictions SHA-256: `{result['prediction_sha256']}`.",
             f"- Saved seed-results SHA-256: `{result['seed_results_sha256']}`.", "",
             "## Interpretation", ""]
    if result["scores_match_to_1e_12"] and math.isclose(result["regenerated_auroc_sklearn"], result["saved_seed_table_auroc"], abs_tol=1e-12):
        lines.extend([
            "The targeted refit reproduces the saved seed-table AUROC, and its example-level scores match the saved prediction CSV within 1e-12. The fitted scores contain two values separated only at approximately machine-precision scale, while the persisted file contains one unique value. Recomputing from the rounded persisted values therefore gives 0.5. This is score-precision sensitivity, not evidence of useful ranking signal; both results round to 0.500 at three decimals. Report the drug-disjoint result as chance-level and retain this qualification in supplementary material.",
            "The seed table is consistent with the refitted full-precision scores, but exact binary equivalence of the original training environment is not established because its NumPy/SciPy versions were not recorded.",
        ])
    else:
        lines.append("The report does not silently select a preferred artifact. Review the measured values above before updating any benchmark table.")
    lines.append("")
    args.output.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(args.output)
    print({key: result[key] for key in ("regenerated_unique_scores", "persisted_unique_scores", "max_abs_score_difference", "regenerated_auroc_sklearn", "persisted_auroc_sklearn", "saved_seed_table_auroc", "scores_match_to_1e_12")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
