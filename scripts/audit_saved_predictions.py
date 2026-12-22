"""Recompute saved Phase 7 AP/AUROC without refitting or changing artifacts.

Only OBSERVED_POSITIVE and UNOBSERVED_CONTROL test rows enter the metrics,
matching the declared Phase 7 evaluation target. Outputs are written under docs/.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import math
from pathlib import Path
from typing import Iterable


ROOT = Path(__file__).resolve().parents[1]
PREDICTIONS = ROOT / "datasets/modeling/phase7_test_predictions.csv"
SEED_RESULTS = ROOT / "datasets/modeling/phase7_seed_results.csv"
OUT_CSV = ROOT / "docs/phase7_saved_prediction_audit.csv"
OUT_MD = ROOT / "docs/phase7_saved_prediction_audit.md"
VALID_LABELS = {"OBSERVED_POSITIVE", "UNOBSERVED_CONTROL"}
TOLERANCE = 1e-9


def average_precision_auc(rows: Iterable[tuple[float, int]]) -> dict[str, float | int]:
    """Compute threshold-grouped AP and tie-correct AUROC from (score, label)."""
    values = list(rows)
    positives = sum(label for _, label in values)
    negatives = len(values) - positives
    if not values or not positives or not negatives:
        raise ValueError("Metrics require at least one positive and one control row.")

    descending = sorted(values, key=lambda item: item[0], reverse=True)
    true_positive = false_positive = 0
    ap = 0.0
    index = 0
    while index < len(descending):
        end = index + 1
        while end < len(descending) and descending[end][0] == descending[index][0]:
            end += 1
        block = descending[index:end]
        new_tp = sum(label for _, label in block)
        true_positive += new_tp
        false_positive += len(block) - new_tp
        ap += (new_tp / positives) * (true_positive / (true_positive + false_positive))
        index = end

    ascending = sorted(values, key=lambda item: item[0])
    positive_rank_sum = 0.0
    index = 0
    while index < len(ascending):
        end = index + 1
        while end < len(ascending) and ascending[end][0] == ascending[index][0]:
            end += 1
        average_rank = ((index + 1) + end) / 2
        positive_rank_sum += average_rank * sum(label for _, label in ascending[index:end])
        index = end
    auc = (positive_rank_sum - positives * (positives + 1) / 2) / (positives * negatives)
    return {"n": len(values), "positives": positives, "controls": negatives,
            "prevalence": positives / len(values), "average_precision": ap, "auroc": auc}


def open_prediction_text(path: Path):
    """Open plain or gzip-compressed prediction CSV text."""
    if path.suffix.casefold() == ".gz":
        return gzip.open(path, "rt", encoding="utf-8-sig", newline="")
    return path.open("r", encoding="utf-8-sig", newline="")


def recompute(predictions_path: Path = PREDICTIONS) -> list[dict]:
    """Group test predictions and recompute metrics for the original model runs."""
    groups: dict[tuple[str, str, str], list[tuple[float, int]]] = {}
    with open_prediction_text(predictions_path) as stream:
        reader = csv.DictReader(stream)
        required = {"split_strategy", "seed", "model", "split", "prediction_score", "observed_control_status"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("Saved prediction table does not match the expected Phase 7 schema.")
        for row in reader:
            if row["split"] != "test" or row["observed_control_status"] not in VALID_LABELS:
                continue
            key = (row["split_strategy"], row["seed"], row["model"])
            label = int(row["observed_control_status"] == "OBSERVED_POSITIVE")
            groups.setdefault(key, []).append((float(row["prediction_score"]), label))
    output = []
    for (strategy, seed, model), values in sorted(groups.items()):
        output.append({"split_strategy": strategy, "seed": seed, "model": model,
                       **average_precision_auc(values)})
    return output


def compare_to_saved(results: list[dict], seed_results_path: Path = SEED_RESULTS) -> list[dict]:
    """Compare recomputed AP/AUROC to the saved benchmark's per-seed table."""
    with seed_results_path.open("r", encoding="utf-8-sig", newline="") as stream:
        expected = {(row["split_strategy"], row["seed"], row["model"]): row
                    for row in csv.DictReader(stream)}
    checked = []
    for result in results:
        key = (result["split_strategy"], result["seed"], result["model"])
        saved = expected.get(key)
        if saved is None:
            checked.append({**result, "comparison": "NO_SAVED_SEED_RESULT"})
            continue
        ap_ok = math.isclose(float(saved["average_precision"]), result["average_precision"],
                             rel_tol=0.0, abs_tol=TOLERANCE)
        auc_ok = math.isclose(float(saved["auroc"]), result["auroc"],
                              rel_tol=0.0, abs_tol=TOLERANCE)
        checked.append({**result, "saved_average_precision": saved["average_precision"],
                        "saved_auroc": saved["auroc"],
                        "comparison": "MATCH" if ap_ok and auc_ok else "MISMATCH"})
    return checked


def write_reports(rows: list[dict], output_dir: Path = OUT_CSV.parent) -> None:
    """Write only new audit reports; never edit model predictions or metrics."""
    output_dir.mkdir(parents=True, exist_ok=True)
    out_csv = output_dir / OUT_CSV.name
    out_md = output_dir / OUT_MD.name
    fields = ["split_strategy", "seed", "model", "n", "positives", "controls", "prevalence",
              "average_precision", "auroc", "saved_average_precision", "saved_auroc", "comparison"]
    with out_csv.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    mismatches = [row for row in rows if row["comparison"] != "MATCH"]
    lines = ["# Saved Phase 7 prediction audit", "",
             "Metrics were recomputed from persisted test prediction rows without training a model or editing research artifacts.",
             "Only `OBSERVED_POSITIVE` and `UNOBSERVED_CONTROL` rows were included; unobserved controls are not verified negatives.",
             "AP groups tied scores at each threshold. AUROC uses average ranks for tied scores.", "",
             f"Comparison outcome: {len(rows) - len(mismatches)}/{len(rows)} split/model rows match the saved seed-results table; mismatches: {len(mismatches)}.", "",
             "| Split | Seed | Model | N | Positives | Controls | Prevalence | AP (recomputed) | AUROC (recomputed) | Saved comparison |",
             "|---|---:|---|---:|---:|---:|---:|---:|---:|---|"]
    for row in rows:
        lines.append(f"| {row['split_strategy']} | {row['seed']} | {row['model']} | {row['n']} | {row['positives']} | {row['controls']} | {row['prevalence']:.6f} | {row['average_precision']:.9f} | {row['auroc']:.9f} | {row['comparison']} |")
    if mismatches:
        lines.extend(["", "## Prediction-file / metric-table difference", "",
                      "At least one persisted metric differs from the metric recomputed from the persisted prediction scores. This readback audit does not refit models or overwrite either artifact. Check any targeted refit report before interpreting the raw difference.", ""])
        for row in mismatches:
            lines.append(f"- `{row['split_strategy']}` seed {row['seed']} {row['model']}: recomputed AP={row['average_precision']:.9f}, AUROC={row['auroc']:.9f}; saved AP={row.get('saved_average_precision', '')}, AUROC={row.get('saved_auroc', '')}.")
        if (ROOT / "docs/phase7_metric_reproduction.md").is_file():
            lines.extend(["", "A targeted refit diagnostic is available at `docs/phase7_metric_reproduction.md`; it compares the disputed prediction row against the recorded training code and reports numerical precision sensitivity when present."])
    lines.extend(["", "The comparison checks AP and AUROC against the saved per-seed result table within absolute tolerance 1e-9.",
                  "This validates arithmetic consistency of persisted predictions and metrics; it does not reproduce training or verify source labels independently.", ""])
    out_md.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="return non-zero if saved metrics disagree")
    parser.add_argument("--predictions", type=Path, default=PREDICTIONS,
                        help="prediction CSV to audit; defaults to the retained Phase 7 artifact")
    parser.add_argument("--seed-results", type=Path, default=SEED_RESULTS,
                        help="per-seed metric CSV to compare; defaults to the retained Phase 7 artifact")
    parser.add_argument("--output-dir", type=Path, default=OUT_CSV.parent,
                        help="directory for new audit CSV/Markdown outputs")
    args = parser.parse_args()
    rows = compare_to_saved(recompute(args.predictions), args.seed_results)
    write_reports(rows, args.output_dir)
    mismatches = [row for row in rows if row["comparison"] != "MATCH"]
    print(f"Compared {len(rows)} saved model/split metric rows; mismatches={len(mismatches)}")
    print(args.output_dir / OUT_MD.name)
    return 1 if args.check and mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
