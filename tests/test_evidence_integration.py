"""API-v2 integration and frozen Phase 8 evidence parity checks."""
from __future__ import annotations

import unittest
import re

from app.analysis_service import AnalysisServiceV2, severity_observations
from app.data_layer import DataLayerV2, ROOT
from app.api import handle_json_request
from app.api import STATIC_FILES, WEB_ROOT
from app.report_pdf import build_report_pdf
from app.data_layer_model import read_csv


class V2IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = AnalysisServiceV2(DataLayerV2())

    def test_runtime_does_not_load_phase6_or_phase7_tables(self):
        self.assertEqual(self.service.data.reference.phase6_features, {})
        self.assertEqual(self.service.data.reference.phase7_predictions, {})

    def test_documented_major_and_response_does_not_expose_model_fields(self):
        result = self.service.analyze({"medicines": ["Tofacitinib", "Everolimus"]})
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["pairs"][0]["verdict"], "DOCUMENTED")
        self.assertEqual(result["pairs"][0]["severity"], "Major")
        self.assertNotIn("model_score", str(result))
        self.assertNotIn("interaction_density", str(result))

    def test_severity_conflict_is_exposed_without_rewriting_selected_severity(self):
        conflict, observed = severity_observations({
            "ddinter_severity": "Major",
            "ddinter_severities_observed": "Moderate | Major",
            "severity_conflict_flag": "true",
        })
        self.assertTrue(conflict)
        self.assertEqual(observed, ["Major", "Moderate"])
        no_conflict, observed = severity_observations({"ddinter_severity": "Minor", "ddinter_severities_observed": "Minor"})
        self.assertFalse(no_conflict)
        self.assertEqual(observed, ["Minor"])

    def test_site_contains_conflict_notice(self):
        app_text = (WEB_ROOT / "app.js").read_text(encoding="utf-8")
        self.assertIn("severity_conflict", app_text)
        self.assertIn("differing severity labels", app_text)

    def test_unknown_severity_drugbank_only_and_no_record_are_distinct(self):
        unknown = self.service.analyze({"medicines": ["Nystatin", "Hydromorphone"]})
        db_only = self.service.analyze({"medicines": ["Ketorolac", "Etanercept"]})
        no_record = self.service.analyze({"medicines": ["Abacavir", "Acamprosate"]})
        self.assertEqual(unknown["pairs"][0]["verdict"], "DOCUMENTED_SEVERITY_UNKNOWN")
        self.assertEqual(db_only["pairs"][0]["verdict"], "SOURCE_REPORTED_ONLY")
        self.assertEqual(no_record["pairs"][0]["verdict"], "NO_RECORD_FOUND")

    def test_brand_generic_duplicate_is_explained_and_no_pair_is_created(self):
        result = self.service.analyze({"medicines": ["Advil", "ibuprofen"]})
        self.assertEqual(result["status"], "validation_error")
        self.assertEqual(result["error"]["code"], "DUPLICATE_CANONICAL_DRUG")
        self.assertEqual(result["pairs"], [])
        self.assertEqual(result["input_resolution"]["effective_drug_count"], 1)
        self.assertEqual(len(result["input_resolution"]["resolved_medicines"]), 1)
        self.assertEqual(len(result["input_resolution"]["duplicate_inputs"]), 1)

    def test_unresolved_identity_is_preserved_and_cannot_assess(self):
        result = self.service.analyze({"medicines": ["Abacavir", "Warfarinn"]})
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["pairs"][0]["verdict"], "CANNOT_ASSESS")
        self.assertTrue(result["input_resolution"]["unresolved_medicines"])

    def test_five_medicine_request_has_all_ten_pairs(self):
        result = self.service.analyze({"medicines": ["Abacavir", "Acamprosate", "Abaloparatide", "Abatacept", "Abciximab"]})
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["regimen"]["pair_count"], 10)
        self.assertEqual(len(result["pairs"]), 10)

    def test_order_invariance_and_frozen_phase8_evidence_parity(self):
        names = ["Tofacitinib", "Everolimus", "Ketorolac"]
        forward = self.service.analyze({"medicines": names})
        reverse = self.service.analyze({"medicines": list(reversed(names))})
        self.assertEqual(forward["regimen"], reverse["regimen"])
        self.assertEqual(forward["pairs"], reverse["pairs"])
        phase8_rows = read_csv(ROOT / "datasets/regimen/pairwise_regimen_results.csv")
        frozen = {(r["regimen_id"], r["pair_id"]): r for r in phase8_rows}
        raw_summary, raw_pairs, _, _ = self.service.data.phase8.generate_pairs(names, self.service.data.reference)
        for pair in raw_pairs:
            old = frozen.get((raw_summary["regimen_id"], pair["pair_id"]))
            if old:
                self.assertEqual(pair["ddi_evidence_status"], old["ddi_evidence_status"])
                self.assertEqual(pair["ddinter_severity"], old["ddinter_severity"])

    def test_exact_prefix_suggestions_and_http_validation(self):
        suggestions = self.service.suggest("adv")
        self.assertTrue(suggestions)
        self.assertTrue(all(item["canonical_drug_id"] for item in suggestions))
        code, response = handle_json_request(b'{bad', self.service)
        self.assertEqual(code, 422)
        self.assertEqual(response["error"]["code"], "MALFORMED_REQUEST")

    def test_local_static_assets_are_present_and_no_runtime_cdn_is_referenced(self):
        for path, (filename, _content_type) in STATIC_FILES.items():
            self.assertTrue((WEB_ROOT / filename).is_file(), path)
        for filename in ("index.html", "app.js", "styles.css", "ui_logic.mjs"):
            text = (WEB_ROOT / filename).read_text(encoding="utf-8")
            self.assertNotRegex(text, re.compile(r"(?:src|href)\s*=\s*['\"]https?://|fetch\(\s*['\"]https?://|@import\s+url\(['\"]?https?://", re.I))
            self.assertNotRegex(text, re.compile(r"(?:^|[/'\"])(?:cdn\.|unpkg\.com|jsdelivr\.net)", re.I))

    def test_source_logos_and_review_paper_are_served_from_local_project_assets(self):
        html_text = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn('/assets/gbdirss-logo.png', html_text)
        self.assertIn("/assets/sources/nlm-logo.jpg", html_text)
        self.assertIn("/assets/sources/drugbank-logo.jpg", html_text)
        self.assertIn("RxNorm · NLM", html_text)
        self.assertIn("/downloads/A_comprehensive_review_of_deep_learning-based_approaches_for_drug-drug_interaction_prediction.pdf", html_text)
        for route, (relative, _content_type) in STATIC_FILES.items():
            self.assertTrue((WEB_ROOT / relative).is_file(), route)

    def test_report_pdf_contains_result_sections_and_visual_elements(self):
        result = self.service.analyze({"medicines": ["Warfarin", "Fluconazole"]})
        pdf = build_report_pdf(result)
        body = pdf.decode("ascii", "ignore")
        self.assertTrue(pdf.startswith(b"%PDF-1.4"))
        self.assertIn("regimen evidence network", body.lower())
        self.assertIn("pair-by-pair evidence", body.lower())
        self.assertIn("evidence sources", body.lower())
        self.assertIn("national library of medicine", body.lower())
        self.assertIn("limitations and important notes", body.lower())
        self.assertIn("warfarin", body.lower())
        self.assertTrue(body.rstrip().endswith("%%EOF"))

    def test_interface_separates_input_screen_from_results_screen(self):
        html_text = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
        app_text = (WEB_ROOT / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="landing-view"', html_text)
        self.assertIn('id="results"', html_text)
        self.assertIn('id="back-to-input"', html_text)
        self.assertIn('id="download-report"', html_text)
        self.assertIn('$("#landing-view").hidden = true', app_text)
        self.assertIn('$("#landing-view").hidden = false', app_text)

    def test_project_guide_stays_below_header_without_extra_navigation_control(self):
        html_text = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
        for section in ("guide-about", "guide-workflow", "guide-evidence", "guide-limits"):
            self.assertIn(f'id="{section}"', html_text)
        self.assertIn('class="project-guide" id="project-guide"', html_text)
        self.assertIn('class="header-tag">Research interface · v2</span>', html_text)
        self.assertNotIn("header-explore", html_text)
        self.assertNotIn("header-menu", html_text)
        self.assertIn("It does not predict an individual's personal risk", html_text)
        self.assertNotIn("historical Phase 7 model", html_text)

    def test_r3_ui_exposes_subtype_and_uses_dashed_mechanism_edge(self):
        app_text = (WEB_ROOT / "app.js").read_text(encoding="utf-8")
        self.assertIn("rule.rule_type", app_text)
        self.assertIn('line-style": "dashed"', app_text)

    def test_demo_ui_uses_source_context_and_presentation_scale_network(self):
        html_text = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
        app_text = (WEB_ROOT / "app.js").read_text(encoding="utf-8")
        css_text = (WEB_ROOT / "styles.css").read_text(encoding="utf-8")
        self.assertNotIn("Explainable AI", html_text)
        self.assertIn('id="source-evidence-panel"', html_text)
        self.assertIn('max-width: 100%', css_text)
        self.assertIn('font-size: 15px', css_text)
        self.assertIn("panel.hidden = explained.length === 0", app_text)
        self.assertIn("summarizes recorded drug-interaction evidence", html_text)
        self.assertIn("height: 500px", css_text)
        self.assertIn('"font-size": 24', app_text)

    def test_2_to_5_validation_edges_and_bad_types(self):
        for names in ([], ["warfarin"], ["a", "b", "c", "d", "e", "f"]):
            with self.subTest(names=names), self.assertRaises(Exception) as error:
                self.service.analyze({"medicines": names})
            self.assertEqual(error.exception.code, "INPUT_COUNT_MUST_BE_2_TO_5")
        for payload in ({"medicines": [" ", "aspirin"]}, {"medicines": ["aspirin", 3]}):
            with self.subTest(payload=payload), self.assertRaises(Exception):
                self.service.analyze(payload)


if __name__ == "__main__":
    unittest.main()
