"""Evidence-verdict and regimen aggregation tests."""
from __future__ import annotations

import unittest

from app.verdicts import pair_verdict, regimen_summary


class VerdictV2Tests(unittest.TestCase):
    def test_six_verdicts_are_reachable(self):
        base = {"identity_status": "RESOLVED", "ddi_evidence_status": "NO_RECORDED_DDI_EVIDENCE", "drugbank_present": "false"}
        cases = [
            ({**base, "ddi_evidence_status": "OBSERVED_MAJOR", "ddinter_severity": "Major"}, [], "DOCUMENTED"),
            ({**base, "ddi_evidence_status": "OBSERVED_UNKNOWN"}, [], "DOCUMENTED_SEVERITY_UNKNOWN"),
            ({**base, "ddi_evidence_status": "DRUGBANK_SUPPORTED_ONLY"}, [], "SOURCE_REPORTED_ONLY"),
            (base, [{"rule_id": "R1", "mechanism_chain": []}], "MECHANISM_FLAGGED"),
            (base, [], "NO_RECORD_FOUND"),
            ({**base, "identity_status": "IDENTITY_UNRESOLVED"}, [], "CANNOT_ASSESS"),
        ]
        self.assertEqual([pair_verdict(row, flags)["verdict"] for row, flags, _ in cases], [expected for _, _, expected in cases])

    def test_source_recorded_ddi_takes_precedence_but_rule_evidence_remains(self):
        pair = {"identity_status": "RESOLVED", "ddi_evidence_status": "OBSERVED_MODERATE", "ddinter_severity": "Moderate", "drugbank_present": "false"}
        result = pair_verdict(pair, [{"rule_id": "R1", "mechanism_chain": [{"source_id": "FDA", "source_record_id": "R1", "evidence_level": "A"}]}])
        self.assertEqual(result["verdict"], "DOCUMENTED")
        self.assertEqual(result["mechanism_chain"][0]["rule_id"], "R1")
        self.assertTrue(result["sources"])

    def test_r3_shared_target_is_labeled_as_biological_overlap(self):
        pair = {"identity_status": "RESOLVED", "ddi_evidence_status": "NO_RECORDED_DDI_EVIDENCE", "drugbank_present": "false"}
        flag = {"rule_id": "R3_SHARED_TARGET", "rule_type": "SHARED_TARGET", "mechanism_chain": []}
        result = pair_verdict(pair, [flag])
        self.assertEqual(result["verdict"], "MECHANISM_FLAGGED")
        self.assertEqual(result["summary"], "Biological overlap (shared target) - not a documented interaction")

    def test_regimen_summary_is_order_invariant_and_reports_nonzero_only(self):
        pairs = [{"pair": ["Drug A", "Drug B"], "verdict": "DOCUMENTED", "severity": "Major"},
                 {"pair": ["Drug B", "Drug C"], "verdict": "MECHANISM_FLAGGED", "severity": None},
                 {"pair": ["Drug D", "Drug E"], "verdict": "NO_RECORD_FOUND", "severity": None}]
        first = regimen_summary(pairs, ["Drug A", "Drug B", "Drug C", "Drug D", "Drug E"])
        second = regimen_summary(list(reversed(pairs)), ["Drug E", "Drug D", "Drug C", "Drug B", "Drug A"])
        self.assertEqual(first, second)
        self.assertEqual(first["highest_observed_severity"], "Major")
        self.assertEqual(first["verdict_counts"], {"DOCUMENTED": 1, "MECHANISM_FLAGGED": 1, "NO_RECORD_FOUND": 1})
        self.assertEqual(first["review_priority_drug"], "Drug B")
        self.assertEqual(first["mechanism_flagged_clusters"], [["Drug B", "Drug C"]])

    def test_output_language_does_not_claim_absence_of_risk_is_safe(self):
        row = {"identity_status": "RESOLVED", "ddi_evidence_status": "NO_RECORDED_DDI_EVIDENCE", "drugbank_present": "false"}
        output = str(pair_verdict(row, [])) + str(regimen_summary([], []))
        self.assertNotIn("safe", output.casefold())


if __name__ == "__main__":
    unittest.main()
