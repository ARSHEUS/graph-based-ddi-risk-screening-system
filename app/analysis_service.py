"""Coordinate exact identity, Phase 8 evidence pairs, v2 rules, and abstaining verdicts."""
from __future__ import annotations

import time

from .validation import validate_payload
from .verdicts import pair_verdict, regimen_summary
from pipeline.mechanism.current_rules import evaluate_pair


LIMITATIONS = [
    "This research prototype is not clinically validated and does not provide medical advice.",
    "The FDA interaction examples are illustrative and not comprehensive; source coverage is incomplete.",
    "Names not exactly resolved to one frozen canonical identity remain unresolved; no fuzzy correction is used.",
    "No matching source record does not establish the absence of risk or interaction.",
    "Mechanism rules express source-supported potential relationships, not clinical causality or effect magnitude.",
    "The full DrugBank mechanism package, ATC codes, and source-defined categories are unavailable in this build.",
    "The project owner attests that included source datasets are official; this prototype does not dynamically verify source releases or access terms.",
]


def severity_observations(pair: dict) -> tuple[bool, list[str]]:
    """Expose source-recorded DDInter labels without changing the selected verdict label."""
    observed = pair.get("ddinter_severities_observed", "")
    if isinstance(observed, str):
        values = [value.strip() for value in observed.split(" | ") if value.strip()]
    elif isinstance(observed, (list, tuple, set)):
        values = [str(value).strip() for value in observed if str(value).strip()]
    else:
        values = []
    selected = pair.get("ddinter_severity", "")
    if selected and selected not in values:
        values.append(selected)
    # Stable case-insensitive order keeps this adapter deterministic across runs.
    values = sorted(set(values), key=lambda value: (value.casefold(), value))
    conflict = str(pair.get("severity_conflict_flag", "false")).casefold() == "true" or len(values) > 1
    return conflict, values


class AnalysisServiceV2:
    """Serve a small regimen using frozen Phase 8 evidence and source-backed v2 rules."""
    def __init__(self, data):
        self.data = data
        self.startup_seconds = getattr(data, "startup_seconds", None)

    def suggest(self, query: str, limit: int = 8) -> list[dict]:
        """Return exact-prefix RxNorm names with resolved canonical mappings only."""
        if not isinstance(query, str) or len(query) > 120:
            return []
        rows = self.data.identity_resolver.suggest(query, min(max(limit, 0), 20))
        for row in rows:
            entity = self.data.reference.entities.get(row["canonical_drug_id"], {})
            row["canonical_name"] = entity.get("ddinter_name", "") or entity.get("drugbank_name", "")
        return rows

    def analyze(self, payload):
        """Validate and analyze all unordered pairs without loading model prediction tables."""
        request = validate_payload(payload)
        names = list(request.medicines)
        summary, raw_pairs, input_rows, duplicates = self.data.phase8.generate_pairs(names, self.data.reference)
        resolved, unresolved = [], []
        unique_ids = set()
        for row in input_rows:
            item = {"input": row.get("original_user_name", ""), "identity_status": row.get("identity_status", ""),
                    "canonical_drug_id": row.get("canonical_drug_id", ""), "resolved_name": row.get("resolved_display_name", ""),
                    "source_identity_ids": row.get("source_identity_ids", ""), "resolution_note": row.get("resolution_note", "")}
            if row.get("identity_status") != "RESOLVED":
                unresolved.append(item)
            elif row.get("canonical_drug_id") not in unique_ids:
                resolved.append(item); unique_ids.add(row.get("canonical_drug_id"))
        if summary.get("validation_status") != "VALID":
            return {"status": "validation_error", "error": {
                "code": "DUPLICATE_CANONICAL_DRUG" if duplicates else "INSUFFICIENT_UNIQUE_MEDICINES",
                "message": "Inputs resolve to fewer than two unique canonical medicines; duplicate identities do not form an interaction pair."},
                "input_resolution": {"original_inputs": names, "resolved_medicines": resolved, "unresolved_medicines": unresolved,
                                     "duplicate_inputs": duplicates, "effective_drug_count": summary.get("effective_unique_medicine_count", 0)},
                "regimen": {"pair_count": 0, "verdict_counts": {}}, "pairs": [], "limitations": LIMITATIONS}
        display_names = {}
        for row in input_rows:
            if row.get("identity_status") == "RESOLVED" and row.get("canonical_drug_id"):
                display_names.setdefault(row["canonical_drug_id"], row.get("resolved_display_name", ""))
        public_pairs = []
        for pair in raw_pairs:
            flags = []
            if pair.get("identity_status") == "RESOLVED":
                flags = evaluate_pair(pair.get("canonical_drug_a", ""), pair.get("canonical_drug_b", ""), self.data.mechanisms)
                for flag in flags:
                    for step in flag.get("mechanism_chain", []):
                        step["drug_name"] = display_names.get(step.get("drug_id", ""), "")
            result = pair_verdict(pair, flags)
            severity_conflict, observed_severities = severity_observations(pair)
            public_pairs.append({"pair": [pair.get("input_drug_a", ""), pair.get("input_drug_b", "")],
                                 "verdict": result["verdict"], "severity": result["severity"],
                                 "severity_conflict": severity_conflict, "observed_severities": observed_severities,
                                 "summary": result["summary"], "mechanism_chain": result["mechanism_chain"],
                                 "sources": result["sources"], "management_note": result["management_note"],
                                 "canonical_pair_id": pair.get("canonical_pair_id", "")})
        # Sort by the exposed stable pair text; no model ranking or input-order effect enters output.
        public_pairs.sort(key=lambda p: (tuple(x.casefold() for x in p["pair"]), p["canonical_pair_id"]))
        regimen = regimen_summary(public_pairs, names)
        return {"status": "success", "input_resolution": {"original_inputs": names,
                "resolved_medicines": resolved, "unresolved_medicines": unresolved,
                "duplicate_inputs": duplicates, "effective_drug_count": summary.get("effective_unique_medicine_count", 0)},
                "regimen": regimen, "pairs": public_pairs, "limitations": LIMITATIONS}
