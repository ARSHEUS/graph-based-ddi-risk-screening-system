"""Stable public response schema and uncertainty language."""
from __future__ import annotations


LIMITATIONS = [
    "The interface accepts at most five medicine names per request.",
    "Identity resolution is exact against the frozen Phase 4.1 crosswalk; unresolved names are never guessed.",
    "DDI and DrugBank outputs reflect the coverage and limitations of the source datasets.",
    "No recorded evidence does not establish safety or absence of an interaction.",
    "Model scores, when available, are ranking signals and are not clinical probabilities or estimates of patient harm.",
    "Phase 7 topology models have limited drug-disjoint generalization; unavailable scores are left blank.",
    "Mechanistic explanations use only Phase 9 evidence and do not establish clinical causality.",
]


def human_evidence_status(pair: dict) -> str:
    """Translate source status codes without collapsing unknown into negative."""
    status = pair.get("ddi_evidence_status", "")
    severity = pair.get("ddinter_severity", "")
    if status == "OBSERVED_MAJOR": return "Major interaction documented"
    if status == "OBSERVED_MODERATE": return "Moderate interaction documented"
    if status == "OBSERVED_MINOR": return "Minor interaction documented"
    if status == "OBSERVED_UNKNOWN": return "Interaction recorded; severity unknown"
    if status == "DRUGBANK_SUPPORTED_ONLY": return "DrugBank evidence only"
    if status == "IDENTITY_UNRESOLVED": return "Identity unresolved"
    return "No recorded DDI evidence"


def format_pair(pair: dict, xai: dict, source_direction=None) -> dict:
    # Scores are surfaced only when Phase 7 persisted one for this pair and topology.
    model_available = pair.get("model_status") == "MODEL_AVAILABLE" and pair.get("model_score", "") != ""
    if model_available:
        model_reason = ""
    elif pair.get("feature_availability", "") not in ("", "BOTH_ENDPOINTS_SEEN"):
        model_reason = "Required topology representation was unavailable."
    else:
        model_reason = "No persisted usable Phase 7 pair-holdout score was available."
    return {
        "drug_a": pair.get("input_drug_a", ""), "drug_b": pair.get("input_drug_b", ""),
        "canonical_drug_a": pair.get("canonical_drug_a", ""), "canonical_drug_b": pair.get("canonical_drug_b", ""),
        "identity_status": pair.get("identity_status", ""), "ddi_status": pair.get("ddi_evidence_status", ""),
        "evidence_status_display": human_evidence_status(pair), "severity": pair.get("ddinter_severity", ""),
        "ddinter_present": pair.get("ddinter_present", "false"), "evidence_note": pair.get("ddinter_evidence_note", ""),
        "drugbank_status": "RECORDED" if pair.get("drugbank_present") == "true" else "NOT_RECORDED",
        "drugbank_evidence": pair.get("drugbank_evidence", ""), "drugbank_record_ids": pair.get("drugbank_interaction_record_ids", ""),
        "drugbank_source_direction": source_direction or [],
        "model": pair.get("model_name", "") if model_available else "",
        "model_support": "Available" if model_available else "Unavailable",
        "model_status": pair.get("model_status", "MODEL_UNAVAILABLE"),
        "model_unavailability_reason": model_reason,
        "model_score": pair.get("model_score", "") if model_available else None,
        "model_score_semantics": "Ranking signal; not a clinical probability." if model_available else "No persisted usable score; no score was imputed.",
        "mechanistic_relation": xai.get("mechanistic_relation", ""), "relationship_types": xai.get("relationship_types", ""),
        "mechanistic_evidence_level": xai.get("mechanistic_evidence_level", "UNKNOWN"),
        "shared_targets": xai.get("shared_targets", ""), "target_action_relation": xai.get("target_action_relation", ""),
        "mechanism_text": xai.get("mechanism_text", ""), "mechanism_source": xai.get("mechanism_source", ""),
        "xai_status": xai.get("xai_status", ""), "explanation": xai.get("explanation", ""),
        "xai_source": xai.get("source", ""), "canonical_pair_id": pair.get("canonical_pair_id", ""),
        "mechanistic_provenance": xai.get("mechanistic_provenance", []),
        "pair_id": pair.get("pair_id", ""), "evidence_provenance": pair.get("evidence_provenance", ""),
    }


def format_regimen(summary: dict, xai: dict | None = None) -> dict:
    """Expose the Phase 8/9 values in a stable external response shape."""
    return {
        "regimen_id": summary.get("regimen_id", ""),
        "total_pairs": summary.get("total_pairs", 0),
        "observed_interaction_pairs": summary.get("observed_interaction_pairs", 0),
        "major_count": summary.get("major_pairs", 0), "moderate_count": summary.get("moderate_pairs", 0),
        "minor_count": summary.get("minor_pairs", 0), "unknown_count": summary.get("unknown_severity_pairs", 0),
        "drugbank_only_pairs": summary.get("drugbank_only_pairs", 0),
        "no_recorded_evidence_pairs": summary.get("no_recorded_evidence_pairs", 0),
        "interaction_density": summary.get("interaction_density", ""),
        "evidence_coverage": summary.get("evidence_coverage", ""),
        "evidence_coverage_numerator": summary.get("evidence_coverage_numerator", 0),
        "evidence_coverage_denominator": summary.get("evidence_coverage_denominator", 0),
        "interacting_drug_count": summary.get("interacting_drug_count", 0),
        "maximum_interaction_degree": summary.get("maximum_interaction_degree", 0),
        "largest_interaction_cluster": summary.get("largest_interacting_cluster_drug_count", 0),
        "highest_observed_severity": summary.get("highest_observed_severity", "None"),
        "central_interaction_drug": summary.get("central_interaction_node", ""),
        "effective_unique_medicine_count": summary.get("effective_unique_medicine_count", 0),
        "unresolved_input_count": summary.get("unresolved_input_count", 0),
        "duplicate_canonical_count": summary.get("duplicate_canonical_count", 0),
        "profile_status": summary.get("regimen_profile_status", ""),
        "mechanistic_explained_pairs": (xai or {}).get("mechanistically_explained_pairs", 0),
        "mechanistic_partially_explained_pairs": (xai or {}).get("partially_explained_pairs", 0),
        "mechanistic_unexplained_pairs": (xai or {}).get("unexplained_pairs", 0),
        "mechanism_coverage": (xai or {}).get("mechanism_coverage", ""),
        "mechanism_coverage_denominator": (xai or {}).get("mechanism_coverage_denominator", ""),
        "target_convergence": (xai or {}).get("target_convergence", ""),
        "regimen_explanation": (xai or {}).get("regimen_explanation", ""),
        "summary_text": summary.get("summary_text", ""),
    }
