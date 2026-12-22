"""Deterministic source-traceable potential mechanism rules for GBDIRSS v2."""
from __future__ import annotations

# Untraceable rows stay excluded; enabling them requires an explicit reviewed edit.
ALLOW_UNTRACEABLE_EVIDENCE = False


def _traceable(row: dict) -> bool:
    """Require row identity and a source record plus text/URL or local provenance."""
    if ALLOW_UNTRACEABLE_EVIDENCE:
        return True
    return bool(
        row.get("source_id")
        and row.get("source_record_id")
        and row.get("evidence_level")
        and (row.get("provenance") or (row.get("source_url") and row.get("source_text")))
    )


def _rule_type(rule_id: str) -> str:
    """Provide a readable subtype without changing each rule's existing ID."""
    return {
        "R1_INHIBITION": "METABOLIC_INHIBITION",
        "R2_INDUCTION": "METABOLIC_INDUCTION",
        "R3_SHARED_TARGET": "SHARED_TARGET",
        "R4_THERAPEUTIC_DUPLICATION": "THERAPEUTIC_DUPLICATION",
        "R5_CATEGORY_OVERLAP": "CATEGORY_OVERLAP",
    }.get(rule_id, rule_id)


def _same_drug(drug_a: str, drug_b: str) -> bool:
    """Prevent self-pair flags, including alias-collapsed identities."""
    return bool(drug_a) and drug_a == drug_b


def evaluate_pair(drug_a: str, drug_b: str, store) -> list[dict]:
    """Evaluate symmetric pair rules and preserve the evidence rows in every chain."""
    if _same_drug(drug_a, drug_b) or not drug_a or not drug_b:
        return []
    found = {}

    def evidence_step(row: dict, drug_id: str, role: str, entity: str) -> dict:
        """Expose the source row identifiers and text for a matched rule."""
        step = {"drug_id": drug_id, "role": role, "entity": entity,
                "source_id": row.get("source_id", ""),
                "source_record_id": row.get("source_record_id", ""),
                "evidence_level": row.get("evidence_level", ""),
                "provenance": row.get("provenance", ""),
                "source_url": row.get("source_url", ""),
                "source_text": row.get("source_text", ""),
                "strength": row.get("strength", "")}
        return {key: value for key, value in step.items() if value not in (None, "")}

    roles_by_drug = {
        drug_a: [r for r in store.enzymes + store.transporters if r.get("drug_id") == drug_a and _traceable(r)],
        drug_b: [r for r in store.enzymes + store.transporters if r.get("drug_id") == drug_b and _traceable(r)],
    }
    for inhibitor, substrate in ((drug_a, drug_b), (drug_b, drug_a)):
        for inhib in roles_by_drug[inhibitor]:
            if inhib.get("role") != "inhibitor":
                continue
            for sub in roles_by_drug[substrate]:
                if sub.get("role") != "substrate" or sub.get("entity") != inhib.get("entity"):
                    continue
                if inhib.get("entity_type") != sub.get("entity_type"):
                    continue
                effect = "may decrease" if sub.get("is_prodrug_activation", "").casefold() == "true" else "may increase"
                key = ("R1_INHIBITION", inhib["entity_type"], inhib["entity"], substrate, effect)
                found[key] = {
                    "rule_id": key[0], "rule_type": _rule_type(key[0]), "direction": effect, "mechanism_chain": [
                        evidence_step(inhib, inhibitor, "inhibitor", inhib["entity"]),
                        evidence_step(sub, substrate, "substrate", sub["entity"]),
                    ], "summary": f"Inhibition of {inhib['entity']} may {effect.removeprefix('may ')} exposure of the substrate drug." if effect != "may decrease" else f"Inhibition of {inhib['entity']} may decrease activation of the prodrug.",
                }
        for inducer in (drug_a, drug_b):
            substrate_drug = drug_b if inducer == drug_a else drug_a
            for induction in roles_by_drug[inducer]:
                if induction.get("role") != "inducer":
                    continue
                for sub in roles_by_drug[substrate_drug]:
                    if sub.get("role") == "substrate" and sub.get("entity_type") == induction.get("entity_type") and sub.get("entity") == induction.get("entity"):
                        key = ("R2_INDUCTION", induction["entity_type"], induction["entity"], substrate_drug)
                        found[key] = {"rule_id": key[0], "rule_type": _rule_type(key[0]), "direction": "may decrease", "mechanism_chain": [
                            evidence_step(induction, inducer, "inducer", induction["entity"]),
                            evidence_step(sub, substrate_drug, "substrate", sub["entity"]),
                        ], "summary": f"Induction of {induction['entity']} may decrease exposure of the substrate drug."}
    target_rows = [r for r in store.targets if r.get("drug_id") in (drug_a, drug_b) and r.get("action", "").strip() and _traceable(r)]
    for left in target_rows:
        for right in target_rows:
            if left["drug_id"] == right["drug_id"] or left.get("target_id") != right.get("target_id"):
                continue
            if not left.get("target_id"):
                continue
            # Canonicalize pair order so symmetric target matches appear once.
            ordered = sorted((left, right), key=lambda row: row["drug_id"])
            left, right = ordered
            key = ("R3_SHARED_TARGET", left["target_id"], left["drug_id"], right["drug_id"], left["action"], right["action"])
            found[key] = {"rule_id": key[0], "rule_type": _rule_type(key[0]), "direction": "potential pharmacodynamic overlap; direction not inferred", "mechanism_chain": [
                evidence_step(left, left["drug_id"], left["action"], left["target_name"] or left["target_id"]),
                evidence_step(right, right["drug_id"], right["action"], right["target_name"] or right["target_id"]),
            ], "summary": f"Both drugs have source-recorded actions at {left['target_name'] or left['target_id']}; this is a potential target overlap."}
    atc = [r for r in store.atc if r.get("drug_id") in (drug_a, drug_b) and r.get("atc_code") and _traceable(r)]
    for left in atc:
        for right in atc:
            if left["drug_id"] != right["drug_id"] and left["atc_code"][:4] == right["atc_code"][:4]:
                key = ("R4_THERAPEUTIC_DUPLICATION", left["atc_code"][:4], left["drug_id"], right["drug_id"])
                found[key] = {"rule_id": key[0], "rule_type": _rule_type(key[0]), "direction": "same ATC level-4 class", "mechanism_chain": [
                    {"drug_id": left["drug_id"], "role": "ATC level-4", "entity": left["atc_code"][:4], "source_id": left["source_id"], "evidence_level": left["evidence_level"]},
                    {"drug_id": right["drug_id"], "role": "ATC level-4", "entity": right["atc_code"][:4], "source_id": right["source_id"], "evidence_level": right["evidence_level"]},
                ], "summary": f"Both drugs share source-recorded ATC level-4 class {left['atc_code'][:4]}."}
    traceable_categories = [r for r in store.categories if _traceable(r)]
    for left in traceable_categories:
        for right in traceable_categories:
            if left.get("drug_id") in (drug_a, drug_b) and right.get("drug_id") in (drug_a, drug_b) and left.get("drug_id") != right.get("drug_id") and left.get("category") == right.get("category"):
                key = ("R5_CATEGORY_OVERLAP", left["category"], left["drug_id"], right["drug_id"])
                found[key] = {"rule_id": key[0], "rule_type": _rule_type(key[0]), "direction": "source-defined category overlap", "mechanism_chain": [
                    {"drug_id": left["drug_id"], "role": "category", "entity": left["category"], "source_id": left["source_id"], "evidence_level": left["evidence_level"]},
                    {"drug_id": right["drug_id"], "role": "category", "entity": right["category"], "source_id": right["source_id"], "evidence_level": right["evidence_level"]},
                ], "summary": f"Both drugs are listed in source-defined category {left['category']}."}
    return [found[key] for key in sorted(found, key=str)]
