"""End-to-end adapter over frozen Phase 8 and Phase 9 rules and outputs."""
from __future__ import annotations

import json
import time
from collections import defaultdict
from .validation import RequestValidationError, validate_payload
from .response_formatter import LIMITATIONS, format_pair, format_regimen


class AnalysisService:
    """Coordinate validation and frozen scientific layers without re-scoring them."""

    def __init__(self, data_layer):
        self.data = data_layer
        self.startup_seconds = getattr(data_layer, "startup_seconds", None)

    def analyze(self, payload):
        # Validate before any identity lookup so malformed user data cannot reach dataset code.
        validated = validate_payload(payload)
        names = list(validated.medicines)
        summary, raw_pairs, input_rows, duplicate_rows = self.data.phase8.generate_pairs(names, self.data.reference)
        if summary.get("validation_status") != "VALID":
            return {"status":"validation_error", "error":{"code":"INSUFFICIENT_UNIQUE_MEDICINES",
                    "message":"At least two unique effective medicine identities are needed to form interaction pairs."},
                    "input_summary":self._input_summary(names,input_rows,duplicate_rows,summary),
                    "regimen":format_regimen(summary),"pairs":[],"mechanistic_explanations":[],
                    "warnings":["Duplicate canonical medicines do not form an artificial interaction pair."],"limitations":LIMITATIONS}
        # Frozen Phase 8/9 rows are regression references; adapters must match their values.
        frozen_regimen = self.data.phase8_regimen_index.get(summary.get("regimen_id", ""))
        frozen_phase9_regimen = self.data.phase9_regimen_index.get(summary.get("regimen_id", ""))
        if frozen_regimen:
            self._assert_equal_fields(summary, frozen_regimen, (
                "total_pairs", "observed_interaction_pairs", "major_pairs", "moderate_pairs", "minor_pairs",
                "unknown_severity_pairs", "interaction_density", "evidence_coverage", "interacting_drug_count",
                "maximum_interaction_degree", "largest_interacting_cluster_drug_count"))
        # Keep evidence, model support, and post-hoc XAI fields together by canonical pair.
        out_pairs=[]
        xai_by_pair=defaultdict(list)
        pair_index=self.data.phase8_pair_index
        for row in raw_pairs:
            frozen = pair_index.get((row.get("regimen_id", ""), row.get("pair_id", "")))
            if frozen:
                self._assert_equal_fields(row, frozen, ("canonical_pair_id","canonical_drug_a","canonical_drug_b",
                    "ddi_evidence_status","ddinter_severity","drugbank_present","model_status","model_score"))
            xai=self.data.explain_pair(row)
            frozen_xai=self.data.phase9_pair_index.get((row.get("regimen_id", ""),row.get("pair_id", "")))
            if frozen_xai:
                self._assert_equal_fields(xai,frozen_xai,("mechanistic_relation","mechanistic_evidence_level",
                    "shared_targets","target_action_relation","mechanism_text","xai_status","explanation"))
            pair=format_pair(row,xai,self.data.interaction_source_direction(row.get("drugbank_interaction_record_ids", "")))
            out_pairs.append(pair)
            xai_by_pair[row.get("pair_id", "")]=[row,xai]
        regimen_xai = self._regimen_xai(summary, raw_pairs)
        if frozen_phase9_regimen:
            self._assert_equal_fields(regimen_xai,frozen_phase9_regimen,("mechanistically_explained_pairs",
                "partially_explained_pairs","unexplained_pairs","mechanism_coverage","overall_xai_status"))
        resolved=[]; unresolved=[]; input_resolutions=[]; resolved_ids=set()
        for row in input_rows:
            item={"input":row["original_user_name"],"identity_status":row["identity_status"],
                  "canonical_drug_id":row["canonical_drug_id"],"resolved_name":row["resolved_display_name"],
                  "source_identity_ids":row["source_identity_ids"],"mapping_id":row["mapping_id"],
                  "resolution_note":row["resolution_note"]}
            input_resolutions.append(item)
            if row["identity_status"]!="RESOLVED":
                unresolved.append(item)
            elif row["canonical_drug_id"] not in resolved_ids:
                resolved.append(item);resolved_ids.add(row["canonical_drug_id"])
        # Warnings state uncertainty explicitly; absence of evidence is never called safe.
        warnings=[]
        if duplicate_rows: warnings.append("One or more inputs share a canonical identity and were deduplicated; no pair was created between them.")
        if unresolved: warnings.append("One or more identities are unresolved. No biological inference or evidence join was made for unresolved pairs.")
        if summary.get("no_recorded_evidence_pairs",0): warnings.append("No-recorded-evidence pairs do not imply safety or absence of interaction.")
        if summary.get("model_unavailable_pair_count",0): warnings.append("Model support is unavailable for some pairs; scores were not imputed.")
        return {"status":"success","request_summary":{"original_inputs":names,"resolved_medicines":resolved,
                "unresolved_medicines":unresolved,"duplicate_inputs":duplicate_rows,
                "input_resolutions":input_resolutions,
                "effective_drug_count":summary.get("effective_unique_medicine_count",0),
                "resolved_drug_count":summary.get("resolved_unique_medicine_count",0),
                "unresolved_drug_count":summary.get("unresolved_input_count",0)},
                "regimen":format_regimen(summary,regimen_xai),"pairs":out_pairs,
                "mechanistic_explanations":[{"pair_id":p["pair_id"],"drug_a":p["drug_a"],"drug_b":p["drug_b"],
                    "mechanistic_relation":p["mechanistic_relation"],"mechanistic_evidence_level":p["mechanistic_evidence_level"],
                    "shared_targets":p["shared_targets"],"target_action_relation":p["target_action_relation"],
                    "mechanism_text":p["mechanism_text"],"xai_status":p["xai_status"],"explanation":p["explanation"],
                    "source":p["xai_source"]} for p in out_pairs],"warnings":warnings,"limitations":LIMITATIONS,
                "provenance":{"phase8_engine":"pipeline/regimen/engine.py",
                    "phase8_frozen_output_match":bool(frozen_regimen),"phase9_frozen_output_match":bool(frozen_phase9_regimen),
                    "phase9_rule_engine":"pipeline/mechanism/frozen_xai.py"}}

    @staticmethod
    def _assert_equal_fields(actual, expected, fields):
        for field in fields:
            a=actual.get(field,""); b=expected.get(field,"")
            if str(a) != str(b):
                raise RuntimeError(f"Frozen phase regression mismatch in {field}: {a!r} != {b!r}")

    def _input_summary(self,names,input_rows,duplicates,summary):
        resolved=[r for r in input_rows if r["identity_status"]=="RESOLVED"]
        unresolved=[r for r in input_rows if r["identity_status"]!="RESOLVED"]
        return {"original_inputs":names,"resolved_medicines":resolved,"unresolved_medicines":unresolved,
                "duplicate_inputs":duplicates,"effective_drug_count":summary.get("effective_unique_medicine_count",0)}

    def _regimen_xai(self,summary,pairs):
        frozen=self.data.phase9_regimen_index.get(summary.get("regimen_id",""))
        if frozen: return frozen
        resolved=[p for p in pairs if p.get("identity_status")=="RESOLVED"]
        xais=[self.data.explain_pair(p) for p in resolved]
        supported=sum(x.get("mechanistic_evidence_level") in ("DOCUMENTED","SUPPORTED") for x in xais)
        direct=sum(x.get("xai_status")=="EXPLAINED_BY_DOCUMENTED_MECHANISM" for x in xais)
        partial=sum(x.get("xai_status") in ("PARTIALLY_EXPLAINED","SUPPORTED_BY_TARGET_OVERLAP","SUPPORTED_BY_TARGET_ACTION") for x in xais)
        unexplained=sum(x.get("xai_status")=="NO_MECHANISTIC_EVIDENCE" for x in xais)
        targets=defaultdict(set); target_name={}
        for p in resolved:
            for cid in (p.get("canonical_drug_a",""),p.get("canonical_drug_b","")):
                for tid,records in self.data.targets_by_drug.get(cid,{}).items():
                    if tid:
                        targets[tid].add(cid); target_name[tid]=records[0].get("target_name",tid)
        convergence=sorted(t for t,drugs in targets.items() if len(drugs)>=2)
        coverage=supported/len(resolved) if resolved else ""
        narrative=[]
        if convergence: narrative.append(f"{len(convergence)} target(s) are documented for at least two resolved regimen drugs; target convergence does not establish increased clinical toxicity.")
        narrative.append(f"Mechanistic evidence coverage is {coverage if coverage != '' else 'unavailable'} ({supported} documented or supported pairs / {len(resolved)} resolvable identity pairs).")
        if unexplained: narrative.append(f"{unexplained} resolvable pair(s) have no mechanistic evidence in the selected records.")
        return {"regimen_id":summary.get("regimen_id",""),"mechanistically_explained_pairs":direct,
                "partially_explained_pairs":partial,"unexplained_pairs":unexplained,
                "mechanism_coverage":coverage,"mechanism_coverage_denominator":"resolvable identity pairs in this Phase 8 regimen, counted once by pair_id",
                "unique_targets":len(targets),"shared_target_count":len(convergence),
                "target_convergence":"TARGET_CONVERGENCE" if convergence else "NONE_OBSERVED",
                "convergent_target_ids":" || ".join(convergence),"convergent_target_names":" || ".join(target_name[t] for t in convergence),
                "overall_xai_status":"IDENTITY_UNRESOLVED" if any(p.get("identity_status")!="RESOLVED" for p in pairs) else ("PARTIALLY_EXPLAINED" if supported and unexplained else "SUPPORTED" if supported else "NO_MECHANISTIC_EVIDENCE"),
                "regimen_explanation":" ".join(narrative)}
