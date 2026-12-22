"""Ensure only explicitly verified gold rows contribute to evaluation."""
from __future__ import annotations

import unittest

from scripts.evaluate_gold import evaluate


class GoldEvaluationTests(unittest.TestCase):
    def test_candidates_never_enter_metrics(self):
        gold = [
            {"pair_id": "verified", "split": "dev", "expected_verdict": "DOCUMENTED", "expected_severity": "Major",
             "expected_mechanism_enzyme": "CYP2C9", "status": "verified"},
            {"pair_id": "candidate", "split": "dev", "expected_verdict": "NO_RECORD_FOUND", "status": "candidate_unverified"},
        ]
        predictions = [{"pair_id": "verified", "predicted_verdict": "DOCUMENTED", "predicted_mechanism_enzyme": "CYP2C9"},
                       {"pair_id": "candidate", "predicted_verdict": "DOCUMENTED", "predicted_mechanism_enzyme": "CYP3A"}]
        report = evaluate(gold, predictions)["dev"]
        self.assertEqual(report["verified_gold_rows"], 1)
        self.assertEqual(report["verdict_agreement"], "1/1")
        self.assertEqual(report["major_mechanism_explained"], "1/1")
        self.assertEqual(report["rule_fired_when_expected_silent"], 0)
        self.assertEqual(report["false_safe_claim_count"], 0)


if __name__ == "__main__":
    unittest.main()
