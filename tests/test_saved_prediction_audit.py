"""Tests for exact, read-only metric recomputation from saved predictions."""
from __future__ import annotations

import csv
import gzip
from pathlib import Path
import tempfile
import unittest

from scripts.audit_saved_predictions import ROOT, average_precision_auc, compare_to_saved, recompute


class SavedPredictionAuditTests(unittest.TestCase):
    def test_perfect_ordering_has_ap_and_auc_one(self):
        result = average_precision_auc([(0.9, 1), (0.8, 1), (0.2, 0), (0.1, 0)])
        self.assertEqual(result["average_precision"], 1.0)
        self.assertEqual(result["auroc"], 1.0)

    def test_constant_scores_equal_prevalence_ap_and_half_auc(self):
        result = average_precision_auc([(0.5, 1), (0.5, 0), (0.5, 1), (0.5, 0)])
        self.assertEqual(result["average_precision"], 0.5)
        self.assertEqual(result["auroc"], 0.5)

    def test_single_class_is_rejected(self):
        with self.assertRaises(ValueError):
            average_precision_auc([(0.8, 1), (0.2, 1)])

    def test_recompute_filters_unlabeled_and_compares_to_saved_metrics(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "tests") as directory:
            root = Path(directory)
            predictions = root / "predictions.csv"
            seed_results = root / "seed_results.csv"
            fields = ["split_strategy", "seed", "model", "split", "prediction_score", "observed_control_status"]
            rows = [
                ["PAIR_HOLDOUT", "2026", "HistGradientBoosting", "test", "0.9", "OBSERVED_POSITIVE"],
                ["PAIR_HOLDOUT", "2026", "HistGradientBoosting", "test", "0.1", "UNOBSERVED_CONTROL"],
                ["PAIR_HOLDOUT", "2026", "HistGradientBoosting", "test", "0.5", "UNLABELED"],
                ["PAIR_HOLDOUT", "2026", "HistGradientBoosting", "train", "0.2", "OBSERVED_POSITIVE"],
            ]
            with predictions.open("w", newline="", encoding="utf-8") as stream:
                writer = csv.writer(stream); writer.writerow(fields); writer.writerows(rows)
            compressed_predictions = root / "predictions.csv.gz"
            with predictions.open("rb") as source, gzip.open(compressed_predictions, "wb") as target:
                target.write(source.read())
            with seed_results.open("w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=["split_strategy", "seed", "model", "average_precision", "auroc"])
                writer.writeheader(); writer.writerow({"split_strategy": "PAIR_HOLDOUT", "seed": "2026", "model": "HistGradientBoosting", "average_precision": "1.0", "auroc": "1.0"})
            result = recompute(predictions)
            self.assertEqual(result[0]["n"], 2)
            self.assertEqual(recompute(compressed_predictions), result)
            checked = compare_to_saved(result, seed_results)
            self.assertEqual(checked[0]["comparison"], "MATCH")


if __name__ == "__main__":
    unittest.main()
