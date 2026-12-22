"""Rule-engine tests use synthetic rows only to exercise general rule logic."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
import csv
from pathlib import Path

from pipeline.mechanism.current_rules import evaluate_pair


def row(drug_id, entity, role, **extra):
    """Create an explicitly synthetic mechanism row for rule behavior tests."""
    return {"drug_id": drug_id, "entity": entity, "role": role, "entity_type": "enzyme",
            "source_id": "SYNTHETIC_TEST_FIXTURE", "source_record_id": "TEST_ONLY", "evidence_level": "C",
            "source_url": "https://example.invalid/test-fixture", "source_text": f"{entity} {role}",
            "is_prodrug_activation": "", **extra}


def store(enzymes=(), transporters=(), targets=(), atc=(), categories=()):
    """Build a small isolated rule input without using clinical claims."""
    return SimpleNamespace(enzymes=list(enzymes), transporters=list(transporters), targets=list(targets),
                           atc=list(atc), categories=list(categories))


class MechanismRuleTests(unittest.TestCase):
    def test_r1_inhibition_positive_and_wrong_role_negative(self):
        substrate = row("B", "CYP2D6", "substrate")
        positive = evaluate_pair("A", "B", store(enzymes=[row("A", "CYP2D6", "inhibitor"), substrate]))
        negative = evaluate_pair("A", "B", store(enzymes=[row("A", "CYP2D6", "inducer"), substrate]))
        self.assertEqual([x["rule_id"] for x in positive], ["R1_INHIBITION"])
        self.assertEqual(positive[0]["direction"], "may increase")
        self.assertNotIn("R1_INHIBITION", [x["rule_id"] for x in negative])

    def test_r1_prodrug_requires_explicit_true_flag(self):
        inhibitor = row("A", "CYP3A", "inhibitor")
        unknown = row("B", "CYP3A", "substrate")
        explicit = row("B", "CYP3A", "substrate", is_prodrug_activation="true")
        self.assertEqual(evaluate_pair("A", "B", store(enzymes=[inhibitor, unknown]))[0]["direction"], "may increase")
        self.assertEqual(evaluate_pair("A", "B", store(enzymes=[inhibitor, explicit]))[0]["direction"], "may decrease")

    def test_untraceable_rows_are_excluded_by_default(self):
        inhibitor = row("A", "CYP2D6", "inhibitor")
        substrate = row("B", "CYP2D6", "substrate")
        for item in (inhibitor, substrate):
            item["source_url"] = ""
            item["source_text"] = ""
            item.pop("source_record_id")
        self.assertEqual(evaluate_pair("A", "B", store(enzymes=[inhibitor, substrate])), [])

    def test_r2_induction_positive_and_wrong_role_negative(self):
        substrate = row("B", "CYP3A", "substrate")
        positive = evaluate_pair("A", "B", store(enzymes=[row("A", "CYP3A", "inducer"), substrate]))
        negative = evaluate_pair("A", "B", store(enzymes=[row("A", "CYP3A", "inhibitor"), substrate]))
        self.assertEqual([x["rule_id"] for x in positive], ["R2_INDUCTION"])
        self.assertEqual(positive[0]["direction"], "may decrease")
        self.assertNotIn("R2_INDUCTION", [x["rule_id"] for x in negative])

    def test_r3_shared_target_requires_source_recorded_action(self):
        a = {"drug_id": "A", "target_id": "T1", "target_name": "Test target", "action": "inhibitor", "source_id": "TEST", "source_record_id": "ROW_A", "provenance": "fixture A", "evidence_level": "B"}
        b = {"drug_id": "B", "target_id": "T1", "target_name": "Test target", "action": "binder", "source_id": "TEST", "source_record_id": "ROW_B", "provenance": "fixture B", "evidence_level": "B"}
        result = evaluate_pair("A", "B", store(targets=[a, b]))
        self.assertEqual([x["rule_id"] for x in result], ["R3_SHARED_TARGET"])
        self.assertEqual([x["source_record_id"] for x in result[0]["mechanism_chain"]], ["ROW_A", "ROW_B"])
        self.assertEqual([x["provenance"] for x in result[0]["mechanism_chain"]], ["fixture A", "fixture B"])
        b["action"] = ""
        self.assertEqual(evaluate_pair("A", "B", store(targets=[a, b])), [])

    def test_r4_uses_atc_level_four_and_is_disabled_without_data(self):
        atc = [{"drug_id": "A", "atc_code": "A10BA02", "source_id": "TEST", "source_record_id": "ATC_A", "evidence_level": "B", "provenance": "fixture"},
               {"drug_id": "B", "atc_code": "A10BB03", "source_id": "TEST", "source_record_id": "ATC_B", "evidence_level": "B", "provenance": "fixture"}]
        result = evaluate_pair("A", "B", store(atc=atc))
        self.assertEqual(result[0]["rule_id"], "R4_THERAPEUTIC_DUPLICATION")
        self.assertEqual(result[0]["mechanism_chain"][0]["entity"], "A10B")
        self.assertEqual(evaluate_pair("A", "B", store()), [])

    def test_r5_source_category_only(self):
        cats = [{"drug_id": "A", "category": "fixture-category", "source_id": "TEST", "source_record_id": "CAT_A", "evidence_level": "B", "provenance": "fixture"},
                {"drug_id": "B", "category": "fixture-category", "source_id": "TEST", "source_record_id": "CAT_B", "evidence_level": "B", "provenance": "fixture"}]
        self.assertEqual(evaluate_pair("A", "B", store(categories=cats))[0]["rule_id"], "R5_CATEGORY_OVERLAP")
        self.assertEqual(evaluate_pair("A", "B", store()), [])

    def test_same_identity_and_argument_order(self):
        rows = [row("A", "CYP2D6", "inhibitor"), row("B", "CYP2D6", "substrate")]
        data = store(enzymes=rows)
        self.assertEqual(evaluate_pair("A", "A", data), [])
        self.assertEqual(evaluate_pair("A", "B", data), evaluate_pair("B", "A", data))


class MechanismDataTests(unittest.TestCase):
    def test_generated_m3_rows_have_traceable_source_and_levels(self):
        root = Path(__file__).resolve().parents[1] / "datasets/mechanism"
        for filename in ("drug_enzyme_role.csv", "drug_transporter_role.csv", "drug_target_action.csv"):
            with (root / filename).open("r", encoding="utf-8-sig", newline="") as stream:
                records = list(csv.DictReader(stream))
            self.assertTrue(records, filename)
            self.assertTrue(all(r.get("source_id") and r.get("evidence_level") for r in records), filename)
        with (root / "drug_atc.csv").open("r", encoding="utf-8-sig", newline="") as stream:
            self.assertEqual(list(csv.DictReader(stream)), [])
        with (root / "drug_category.csv").open("r", encoding="utf-8-sig", newline="") as stream:
            self.assertEqual(list(csv.DictReader(stream)), [])

    def test_real_fda_rows_can_drive_source_linked_rule(self):
        from app.mechanism import MechanismStore
        data = MechanismStore()
        by_key = {}
        for item in data.enzymes:
            by_key.setdefault(item["entity"], {"inhibitor": None, "substrate": None})
            if item["role"] in ("inhibitor", "substrate"):
                by_key[item["entity"]][item["role"]] = item["drug_id"]
        example = next((roles for roles in by_key.values() if roles["inhibitor"] and roles["substrate"] and roles["inhibitor"] != roles["substrate"]), None)
        self.assertIsNotNone(example)
        flags = evaluate_pair(example["inhibitor"], example["substrate"], data)
        self.assertTrue(any(flag["rule_id"] == "R1_INHIBITION" for flag in flags))


if __name__ == "__main__":
    unittest.main()
