"""Behavior tests for the non-destructive dataset audit utility."""
from __future__ import annotations

import csv
from pathlib import Path
import tempfile
import unittest

from scripts.audit_data_integrity import EXPECTED_FILES, ROOT, audit_file


class DataIntegrityAuditTests(unittest.TestCase):
    def _fixture(self, content: str, name: str = "fixture.csv") -> Path:
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "tests")
        path = Path(self.temp.name) / name
        path.write_text(content, encoding="utf-8", newline="")
        return path

    def tearDown(self):
        if hasattr(self, "temp"):
            self.temp.cleanup()

    def test_ddinter_audit_counts_bad_rows_and_severity_without_mutation(self):
        spec = EXPECTED_FILES[0]
        original = (
            "DDInterID_A,Drug_A,DDInterID_B,Drug_B,Level\n"
            "DDInter1,A,DDInter2,B,Major\n"
            "DDInter2,B,DDInter1,A,Unknown\n"
            "invalid,C,DDInter4,D,Unexpected\n"
            "DDInter5,E,,F,Minor\n"
        )
        path = self._fixture(original)
        result = audit_file(path, spec)
        self.assertEqual(result["status"], "SCHEMA_FAIL")
        self.assertEqual(result["row_count"], 4)
        self.assertEqual(result["missing_required_values"], 1)
        self.assertEqual(result["malformed_identifiers"], 1)
        self.assertEqual(result["repeated_unordered_pairs"], 1)
        self.assertEqual(result["unexpected_severity_values"], '["Unexpected"]')
        self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_rxnorm_extract_is_headerless_and_fixed_width(self):
        spec = next(item for item in EXPECTED_FILES if item["path"].endswith("RXNREL.csv"))
        path = self._fixture(",".join(["x"] * 16) + "\n" + ",".join(["y"] * 15) + "\n")
        result = audit_file(path, spec)
        self.assertEqual(result["header"], "<no header; fixed-width extract>")
        self.assertEqual(result["row_count"], 2)
        self.assertEqual(result["malformed_rows"], 1)
        self.assertEqual(result["status"], "SCHEMA_FAIL")

    def test_missing_source_is_reported_without_guessing(self):
        spec = EXPECTED_FILES[2]
        path = ROOT / "datasets" / "not-a-real-source-file.csv"
        result = audit_file(path, spec)
        self.assertEqual(result["status"], "MISSING")
        self.assertIn("no inference", result["notes"])


if __name__ == "__main__":
    unittest.main()
