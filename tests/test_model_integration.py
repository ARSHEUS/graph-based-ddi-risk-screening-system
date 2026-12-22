"""Guard the current website boundary between evidence and historical ML."""
from __future__ import annotations

import unittest

from app.analysis_service import AnalysisServiceV2
from app.data_layer import DataLayerV2


class CurrentModelBoundaryTests(unittest.TestCase):
    """Ensure the evidence-first website never implies a live model score."""

    @classmethod
    def setUpClass(cls):
        # The supported site loads Phase 4/5 evidence and v2 mechanism rules only.
        cls.service = AnalysisServiceV2(DataLayerV2())

    def test_historical_model_tables_are_not_loaded_by_website(self):
        # Phase 6/7 results remain research artifacts, not current request inputs.
        self.assertEqual(self.service.data.reference.phase6_features, {})
        self.assertEqual(self.service.data.reference.phase7_predictions, {})

    def test_analysis_does_not_expose_model_score_or_probability(self):
        # Avoid presenting historical benchmark scores as per-regimen predictions.
        result = self.service.analyze({"medicines": ["Tofacitinib", "Everolimus"]})
        self.assertEqual(result["status"], "success")
        self.assertNotIn("model_score", str(result).casefold())
        self.assertNotIn("probability_of_harm", str(result).casefold())

    def test_benchmark_report_states_drug_disjoint_failure(self):
        # Preserve the important negative generalization result in the checked-in report.
        from pathlib import Path

        report = (Path(__file__).resolve().parents[1] / "datasets/modeling/phase7_model_benchmark_report.md")
        text = report.read_text(encoding="utf-8").casefold()
        self.assertIn("drug-disjoint", text)
        self.assertIn("auroc", text)
        self.assertIn("0.5000", text)
        self.assertIn("scores are not clinical risk probabilities", text)


if __name__ == "__main__":
    unittest.main()
