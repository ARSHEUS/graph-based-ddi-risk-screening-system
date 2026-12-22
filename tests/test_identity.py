"""Tests for exact, abstaining RxNorm identity resolution in v2."""
from __future__ import annotations

import csv
import os
import tempfile
import unittest
from pathlib import Path

from app.identity import IdentityResolverV2


ROOT = Path(__file__).resolve().parents[1]
LOOKUP = ROOT / "datasets" / "identity" / "identity_lookup.csv"
NAME_LIST = ROOT / "tests" / "data" / "name_list.csv"


class IdentityV2Tests(unittest.TestCase):
    """Exercise source-backed exact aliases and abstention behavior."""

    @classmethod
    def setUpClass(cls):
        # Reuse the generated exact lookup so tests do not load raw RRF on every case.
        cls.resolver = IdentityResolverV2(LOOKUP)

    def test_case_and_whitespace_normalization_is_exact(self):
        """Case and surrounding whitespace normalize to the exact same source term."""
        expected = self.resolver.resolve("warfarin")
        actual = self.resolver.resolve("  WARFARIN  ")
        self.assertEqual(actual["status"], "RESOLVED")
        self.assertEqual(actual["canonical_drug_id"], expected["canonical_drug_id"])

    def test_brand_alias_uses_source_relationship(self):
        """The RxNorm brand name Advil maps through its recorded ingredient relation."""
        brand = self.resolver.resolve("Advil")
        generic = self.resolver.resolve("ibuprofen")
        self.assertEqual(brand["status"], "RESOLVED")
        self.assertEqual(brand["canonical_drug_id"], generic["canonical_drug_id"])
        self.assertIn("RXNREL:", brand["source_record_ids"])

    def test_salt_alias_uses_explicit_rxnorm_relationship(self):
        """The RxNorm precise-ingredient form resolves via its recorded IN relationship."""
        salt = self.resolver.resolve("warfarin sodium")
        ingredient = self.resolver.resolve("warfarin")
        self.assertEqual(salt["status"], "RESOLVED")
        self.assertEqual(salt["canonical_drug_id"], ingredient["canonical_drug_id"])
        self.assertIn("RXNREL:", salt["source_record_ids"])

    def test_unknown_name_is_unresolved_without_fuzzy_correction(self):
        """An unknown spelling does not inherit a nearby known drug identity."""
        result = self.resolver.resolve("warfarinn")
        self.assertEqual(result["status"], "UNRESOLVED")
        self.assertEqual(result["reason"], "NO_EXACT_RXNORM_TERM")

    def test_ambiguous_candidates_abstain(self):
        """Conflicting exact canonical candidates produce AMBIGUOUS, never auto-pick."""
        fields = ["normalized_name", "matched_string", "term_types", "rxcui_ids", "ingredient_rxcui_ids",
                  "canonical_drug_ids", "resolution_status", "reason", "source_id", "source_record_ids"]
        base = {field: "" for field in fields}
        rows = []
        for canonical in ("CANONICAL_A", "CANONICAL_B"):
            row = dict(base)
            row.update({"normalized_name": "shared alias", "matched_string": "Shared Alias", "canonical_drug_ids": canonical,
                        "resolution_status": "RESOLVED", "rxcui_ids": canonical, "ingredient_rxcui_ids": canonical})
            rows.append(row)
        # Keep the scratch file inside the writable workspace on Windows sandbox runs.
        with tempfile.TemporaryDirectory(dir=ROOT) as temp_dir:
            path = Path(temp_dir) / "lookup.csv"
            with path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
            result = IdentityResolverV2(path).resolve("Shared Alias")
        self.assertEqual(result["status"], "AMBIGUOUS")
        self.assertEqual(result["canonical_drug_id"], "")

    def test_fda_identity_name_list_has_source_provenance(self):
        """The automated evaluation list is traceable to the captured FDA table rows."""
        with NAME_LIST.open("r", encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 239)
        self.assertTrue(all(row["source_id"] == "FDA_CYP_EXAMPLES_20261009" for row in rows))
        self.assertTrue(all(row["source_record_ids"].startswith("FDA_TABLE1_ROW_") for row in rows))

    def test_suggestions_are_exact_prefix_and_deterministic(self):
        """Suggestions only contain resolved aliases and have stable order/limit."""
        suggestions = self.resolver.suggest("adv", limit=3)
        self.assertTrue(suggestions)
        self.assertEqual(suggestions[0]["matched_string"], "Advil")
        self.assertTrue(all(row["canonical_drug_id"] for row in suggestions))
        self.assertEqual(suggestions, self.resolver.suggest("ADV", limit=3))
        self.assertEqual(self.resolver.suggest("adv", limit=0), [])


if __name__ == "__main__":
    unittest.main()
