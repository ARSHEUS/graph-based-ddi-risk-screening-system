"""Read-only startup cache around frozen Phase 8/9 artifacts."""
from __future__ import annotations

import csv
import importlib.util
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PHASE8_PATH = ROOT / "pipeline" / "regimen" / "engine.py"
PHASE9_PATH = ROOT / "pipeline" / "mechanism" / "frozen_xai.py"


def _load_module(path: Path, name: str):
    """Load a frozen phase module from its stable repository path."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load frozen pipeline module: {path.name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def read_csv(path: Path) -> list[dict[str, str]]:
    """Read a repository table as strings so source values are not coerced."""
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


class DataLayer:
    """Loads lookups once; never writes to dataset sources."""
    def __init__(self):
        # Import the existing Phase 8/9 implementations rather than copying their rules.
        self.phase8 = _load_module(PHASE8_PATH, "gbdirss_frozen_phase8")
        self.phase9 = _load_module(PHASE9_PATH, "gbdirss_frozen_phase9")
        self.reference = self.phase8.load_reference()
        datasets = ROOT / "datasets"
        self.phase8_pairs = read_csv(datasets / "regimen" / "pairwise_regimen_results.csv")
        self.phase8_regimens = read_csv(datasets / "regimen" / "regimen_summary.csv")
        self.phase9_pairs = read_csv(datasets / "xai" / "pairwise_explanations.csv")
        self.phase9_regimens = read_csv(datasets / "xai" / "regimen_explanations.csv")
        self.phase9_evidence = read_csv(datasets / "xai" / "mechanistic_evidence.csv")
        # Build process-local lookup indexes once; source CSVs remain read-only.
        self.targets_by_drug: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
        for row in self.reference.source_records.get("phase5_drug_targets", []):
            canonical = row.get("canonical_drug_id", "")
            if canonical:
                self.targets_by_drug[canonical][row.get("target_id", "")].append(row)
        self.mechanisms_by_db: dict[str, list[dict]] = defaultdict(list)
        for row in self.reference.source_records.get("phase5_drugbank_mechanisms", []):
            self.mechanisms_by_db[row.get("drugbank_id", "")].append(row)
        self.phase8_pair_index = {(r.get("regimen_id", ""), r.get("pair_id", "")): r for r in self.phase8_pairs}
        self.phase9_pair_index = {(r.get("regimen_id", ""), r.get("pair_id", "")): r for r in self.phase9_pairs}
        self.phase9_evidence_index: dict[tuple[str,str],list[dict]] = defaultdict(list)
        for r in self.phase9_evidence:
            self.phase9_evidence_index[(r.get("regimen_id", ""),r.get("pair_id", ""))].append(r)
        self.phase8_regimen_index = {r.get("regimen_id", ""): r for r in self.phase8_regimens}
        self.phase9_regimen_index = {r.get("regimen_id", ""): r for r in self.phase9_regimens}
        self.drugbank_interaction_sources: dict[str,list[dict]] = defaultdict(list)
        for r in read_csv(datasets / "integrated" / "drugbank_interactions.csv"):
            source={"source_record_id":r.get("source_record_ids", ""),
                    "drugbank_id_a":r.get("drugbank_id_a", ""),"drugbank_name_a":r.get("drugbank_name_a", ""),
                    "drugbank_id_b":r.get("drugbank_id_b", ""),"drugbank_name_b":r.get("drugbank_name_b", ""),
                    "provenance":r.get("provenance", "")}
            for source_id in (r.get("source_record_ids","").split(" || ")):
                if source_id: self.drugbank_interaction_sources[source_id].append(source)

    def find_identity(self, name: str) -> dict:
        return self.phase8.resolve_input(name, self.reference)

    def interaction_source_direction(self, record_ids: str) -> list[dict]:
        out=[]
        for source_id in sorted({x.strip() for x in (record_ids or "").split("||") if x.strip()}):
            out.extend(self.drugbank_interaction_sources.get(source_id,[]))
        return out

    def explain_pair(self, pair: dict) -> dict:
        # Prefer frozen Phase 9 values whenever this generated regimen/pair is represented there.
        frozen = self.phase9_pair_index.get((pair.get("regimen_id", ""), pair.get("pair_id", "")))
        if frozen:
            return {
                "mechanistic_relation": frozen["mechanistic_relation"],
                "relationship_types": frozen.get("relationship_types", frozen["mechanistic_relation"]),
                "mechanistic_evidence_level": frozen["mechanistic_evidence_level"],
                "shared_targets": frozen["shared_targets"],
                "target_action_relation": frozen["target_action_relation"],
                "mechanism_text": frozen["mechanism_text"],
                "mechanism_source": frozen["mechanism_source"],
                "mechanistic_provenance": self.phase9_evidence_index.get((pair.get("regimen_id", ""),pair.get("pair_id", "")),[]),
                "xai_status": frozen["xai_status"],
                "explanation": frozen["explanation"],
                "source": "FROZEN_PHASE9_OUTPUT",
            }
        if pair.get("identity_status") != "RESOLVED":
            return {"mechanistic_relation":"IDENTITY_UNRESOLVED", "relationship_types":"IDENTITY_UNRESOLVED",
                    "mechanistic_evidence_level":"UNKNOWN", "shared_targets":"", "target_action_relation":"NOT_APPLICABLE",
                    "mechanism_text":"", "mechanism_source":"", "xai_status":"IDENTITY_UNRESOLVED",
                    "explanation":"Identity is unresolved; no biological inference was made for this pair.", "source":"FROZEN_PHASE9_RULE_ADAPTER"}
        ca, cb = pair.get("canonical_drug_a", ""), pair.get("canonical_drug_b", "")
        ta, tb = self.targets_by_drug.get(ca, {}), self.targets_by_drug.get(cb, {})
        entity_a, entity_b = self.reference.entities.get(ca, {}), self.reference.entities.get(cb, {})
        mechs = self.mechanisms_by_db.get(entity_a.get("drugbank_id", ""), []) + self.mechanisms_by_db.get(entity_b.get("drugbank_id", ""), [])
        # Phase 8's exact joined evidence record supplies source descriptions and record provenance.
        pair_key = self.phase8.canonical_pair_key(ca, cb)
        evidence = self.reference.evidence.get(pair_key, {})
        desc = evidence.get("drugbank_interaction_evidence", "")
        direct_records = []
        if desc and desc != "not observed in DrugBank":
            direct_records = [{"interaction_description": desc, "source_record_ids": evidence.get("drugbank_interaction_record_ids", ""),
                               "drugbank_id_a": entity_a.get("drugbank_id", ""), "drugbank_id_b": entity_b.get("drugbank_id", ""),
                               "provenance": evidence.get("drugbank_interaction_provenance", "")}]
        shared, direct, rel, level, xstatus, actions, set_a, set_b = self.phase9.relationship(ta, tb, mechs, direct_records)
        target_names = {}
        for rows in list(ta.values()) + list(tb.values()):
            for row in rows: target_names[row.get("target_id", "")] = row.get("target_name", "")
        names = sorted({target_names.get(t, "") for t in shared if target_names.get(t, "")})
        action_labels = sorted({label for _, label in actions})
        action_rel = ";".join(action_labels) if action_labels else ("ACTION_INFORMATION_UNAVAILABLE" if shared else "NOT_APPLICABLE")
        rel_types=[]
        if direct: rel_types.append("DOCUMENTED_DRUG_INTERACTION_MECHANISM")
        if shared: rel_types += ["SHARED_TARGET", "TARGET_OVERLAP"]
        if "SAME_TARGET_SAME_ACTION" in action_labels: rel_types.append("TARGET_ACTION_CONVERGENCE")
        if mechs and not direct and not shared: rel_types.append("MECHANISM_EVIDENCE_ONLY")
        if not rel_types: rel_types.append("NO_MECHANISTIC_EVIDENCE")
        mechanism_text=" || ".join(sorted({r.get("interaction_description", "") for r in direct if r.get("interaction_description")} |
                                         {r.get("mechanism", "") for r in mechs if r.get("mechanism")}))
        provenance=" || ".join(sorted({r.get("provenance", "") for r in direct + mechs if r.get("provenance")}))
        target_provenance=[]
        for tid in shared:
            for drug,records in ((ca,ta[tid]),(cb,tb[tid])):
                for r in records:
                    target_provenance.append({"relationship_type":"SHARED_TARGET","source_dataset":"DrugBank targets",
                        "source_record":r.get("target_evidence_id", ""),"source_drug_id":r.get("drugbank_id",drug),
                        "target_id":tid,"target_name":r.get("target_name", ""),"action":r.get("action", ""),
                        "provenance":r.get("provenance", "")})
        for r in mechs:
            target_provenance.append({"relationship_type":"DRUGBANK_DRUG_MECHANISM","source_dataset":"DrugBank drug mechanism",
                "source_record":r.get("mechanism_evidence_id", ""),"source_drug_id":r.get("drugbank_id", ""),
                "target_id":"","target_name":"","action":"","mechanism_text":r.get("mechanism", ""),
                "provenance":r.get("provenance", "")})
        for r in direct:
            target_provenance.append({"relationship_type":"DOCUMENTED_DRUG_INTERACTION_MECHANISM","source_dataset":"DrugBank interaction",
                "source_record":r.get("source_record_ids", ""),"source_drug_id":r.get("drugbank_id_a", "")+" || "+r.get("drugbank_id_b", ""),
                "target_id":"","target_name":"","action":"","mechanism_text":r.get("interaction_description", ""),
                "provenance":r.get("provenance", "")})
        if shared:
            explanation=f"{pair.get('input_drug_a','')} and {pair.get('input_drug_b','')} share documented target(s): {', '.join(names) if names else ', '.join(shared)}. This supports a potential mechanistic relationship; it does not independently prove the clinical DDI."
        elif direct:
            explanation="DrugBank records pair-level interaction text that meets the deterministic explicit-mechanism rule. The source text is preserved verbatim; it is not a clinical risk probability."
        elif mechs:
            explanation="DrugBank drug-level mechanism evidence is available, but the current target records do not establish target overlap or a pair-specific mechanism."
        else:
            explanation="No mechanistic evidence was available in the selected frozen records. This is missing dataset evidence, not evidence that no mechanism exists."
        return {"mechanistic_relation":rel,"relationship_types":";".join(rel_types),"mechanistic_evidence_level":level,
                "shared_targets":" || ".join(names),"target_action_relation":action_rel,"mechanism_text":mechanism_text,
                "mechanism_source":provenance,"mechanistic_provenance":target_provenance,
                "xai_status":xstatus,"explanation":explanation,"source":"FROZEN_PHASE9_RULE_ADAPTER"}
