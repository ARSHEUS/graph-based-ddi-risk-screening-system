"""Load only exact identity, Phase 5 evidence, and v2 mechanism data at startup."""
from __future__ import annotations

import importlib.util
import sys
from collections import defaultdict
from pathlib import Path

from .identity import IdentityResolverV2, normalize_name
from .mechanism import MechanismStore

ROOT = Path(__file__).resolve().parents[1]
PHASE8_PATH = ROOT / "pipeline/regimen/engine.py"


def load_phase8_module():
    """Load the frozen Phase 8 functions used for pair creation and evidence classification."""
    spec = importlib.util.spec_from_file_location("gbdirss_v2_frozen_phase8", PHASE8_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("Frozen Phase 8 engine is unavailable.")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def load_reference_without_model(phase8):
    """Build a Phase 8 reference from Phase 4/5 files, leaving Phase 6/7 maps empty."""
    data = phase8.DATA
    crosswalk = phase8.read_csv(phase8.IDENTITY)
    unresolved_rows = phase8.read_csv(phase8.UNRESOLVED)
    entity_rows = phase8.read_csv(data / "integrated/drug_entities.csv")
    entity_by_ddi = {r["ddinter_id"]: r for r in entity_rows if r.get("ddinter_id")}
    entity_by_db = {r["drugbank_id"]: r for r in entity_rows if r.get("drugbank_id")}
    entities = {r["canonical_drug_id"]: r for r in entity_rows}
    confirmed, unresolved = defaultdict(list), defaultdict(list)
    for row in crosswalk:
        if row.get("identity_status") != "CONFIRMED_IDENTITY":
            continue
        ddi, db = entity_by_ddi.get(row.get("ddinter_id", "")), entity_by_db.get(row.get("drugbank_id", ""))
        canonical = {x["canonical_drug_id"] for x in (ddi, db) if x}
        if len(canonical) != 1:
            continue
        canonical_id = next(iter(canonical))
        alias = {"canonical_drug_id": canonical_id, "ddinter_id": row.get("ddinter_id", ""),
                 "drugbank_id": row.get("drugbank_id", ""), "ddinter_name": row.get("ddinter_name", ""),
                 "drugbank_name": row.get("drugbank_name", ""), "mapping_id": row.get("mapping_id", "")}
        for name in (alias["ddinter_name"], alias["drugbank_name"]):
            if normalize_name(name):
                confirmed[normalize_name(name)].append(alias)
    for row in unresolved_rows:
        alias = {"mapping_id": row.get("mapping_id", ""), "ddinter_id": row.get("ddinter_id", ""),
                 "drugbank_id": row.get("drugbank_id", ""), "ddinter_name": row.get("ddinter_name", ""),
                 "drugbank_name": row.get("drugbank_name", ""), "reason_unresolved": row.get("reason_unresolved", "")}
        for name in (alias["ddinter_name"], alias["drugbank_name"]):
            if normalize_name(name):
                unresolved[normalize_name(name)].append(alias)
    evidence_view = {phase8.canonical_pair_key(r["canonical_drug_a"], r["canonical_drug_b"]): r
                     for r in phase8.read_csv(data / "integrated/evidence_view.csv")}
    evidence = {phase8.canonical_pair_key(r["canonical_drug_a"], r["canonical_drug_b"]):
                {**r, **evidence_view.get(phase8.canonical_pair_key(r["canonical_drug_a"], r["canonical_drug_b"]), {})}
                for r in phase8.read_csv(data / "integrated/canonical_ddi_relationships.csv")}
    interaction_rows = defaultdict(list)
    interactions = phase8.read_csv(data / "integrated/drugbank_interactions.csv")
    for row in interactions:
        key = phase8.canonical_pair_key(row["canonical_drug_a"], row["canonical_drug_b"])
        interaction_rows[key].append(row)
    for key, record in evidence.items():
        rows = interaction_rows.get(key, [])
        if rows:
            record["drugbank_interaction_evidence"] = " || ".join(sorted({r["interaction_description"] for r in rows if r.get("interaction_description")}))
            record["drugbank_interaction_record_ids"] = " || ".join(sorted({r["source_record_ids"] for r in rows if r.get("source_record_ids")}))
            record["drugbank_interaction_provenance"] = " || ".join(sorted({r["provenance"] for r in rows if r.get("provenance")}))
    source_records = {
        "phase5_drug_targets": phase8.read_csv(data / "integrated/drug_targets.csv"),
        "phase5_drugbank_mechanisms": phase8.read_csv(data / "integrated/drugbank_mechanisms.csv"),
        "phase5_unresolved_identity_links": phase8.read_csv(data / "integrated/unresolved_identity_links.csv"),
    }
    ref = phase8.ReferenceData(dict(confirmed), dict(unresolved), entities, evidence, {}, {}, source_records)
    # Extend only with exact RxNorm aliases bridged to an existing frozen canonical ID.
    rxn = IdentityResolverV2()
    for name in sorted(rxn.by_name):
        result = rxn.resolve(name)
        canonical_id = str(result.get("canonical_drug_id", ""))
        if result.get("status") != "RESOLVED" or canonical_id not in entities or name in ref.unresolved_aliases:
            continue
        entity = entities[canonical_id]
        ref.confirmed_aliases.setdefault(name, []).append({
            "canonical_drug_id": canonical_id, "ddinter_id": entity.get("ddinter_id", ""),
            "drugbank_id": entity.get("drugbank_id", ""), "ddinter_name": entity.get("ddinter_name", ""),
            "drugbank_name": entity.get("drugbank_name", ""), "mapping_id": "RXNORM_V2",
            "source_identity_ids": "RxNorm:" + str(result.get("rxnorm_concept_ids", "")),
        })
    return ref


class DataLayerV2:
    """Read-only cached Phase 4/5 plus mechanism inputs; no Phase 6/7 table is opened."""
    def __init__(self):
        self.phase8 = load_phase8_module()
        self.reference = load_reference_without_model(self.phase8)
        self.mechanisms = MechanismStore()
        self.identity_resolver = IdentityResolverV2()
        self.startup_seconds = 0.0

    def find_identity(self, name: str) -> dict:
        """Resolve through Phase 8's frozen rules after adding exact RxNorm aliases."""
        resolved = self.phase8.resolve_input(name, self.reference)
        if resolved.get("identity_status") == "RESOLVED" and "RXNORM_V2" in resolved.get("mapping_id", ""):
            rxn = self.identity_resolver.resolve(name)
            if rxn.get("status") == "RESOLVED":
                resolved["source_identity_ids"] = "RxNorm:" + str(rxn.get("rxnorm_concept_ids", ""))
                resolved["resolution_note"] = "Exact RxNorm name/synonym bridged to a frozen Phase 4.1 canonical identity."
        return resolved
