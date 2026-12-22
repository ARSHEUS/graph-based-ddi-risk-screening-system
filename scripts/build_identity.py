"""Build exact RxNorm v2 identity artifacts without editing frozen Phase 1–9 files."""
from __future__ import annotations

import csv
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.identity import IdentityResolverV2, normalize_name


EXTERNAL = ROOT / "datasets" / "external" / "rxnorm_full" / "rrf"
AUDIT = ROOT / "datasets" / "audit"
INTEGRATED = ROOT / "datasets" / "integrated"
OUT = ROOT / "datasets" / "identity"
NAME_LIST = ROOT / "tests" / "data" / "name_list.csv"
SOURCE_ID = "RXNORM_PRESCRIBABLE_20261005"
SAB_ALLOW = {"RXNORM", "MTHSPL"}
ALIAS_TTYS = {"IN", "PIN", "SY", "BN"}
INGREDIENT_RELATIONS = {
    "has_active_moiety", "active_moiety_of", "has_active_ingredient", "active_ingredient_of",
    "has_ingredient", "ingredient_of", "has_precise_ingredient", "precise_ingredient_of",
    "has_tradename", "tradename_of", "form_of", "has_form",
}
PIN_TO_INGREDIENT_RELATIONS = {"has_active_moiety", "active_moiety_of", "form_of", "has_form"}


def read_csv(path: Path) -> list[dict[str, str]]:
    """Read frozen tables as strings while preserving their source representation."""
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    """Write a deterministic v2 output with fixed column order and line endings."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    """Hash source/output files incrementally for the v2 build manifest."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_rxnorm() -> tuple[dict, dict, dict, dict]:
    """Load exact RxNorm aliases, concepts, and only relevant ingredient relations."""
    concepts: dict[str, set[str]] = defaultdict(set)
    aliases_by_concept: dict[str, list[dict[str, str]]] = defaultdict(list)
    aliases_by_name: dict[str, list[dict[str, str]]] = defaultdict(list)
    rxaui_to_rxcui: dict[str, str] = {}

    # Read RXNCONSO once to build term identity and AUI-to-CUI evidence indexes.
    conso_path = EXTERNAL / "RXNCONSO.RRF"
    with conso_path.open("r", encoding="utf-8", newline="") as stream:
        for row_number, row in enumerate(csv.reader(stream, delimiter="|"), start=1):
            if len(row) < 16 or row[11] not in SAB_ALLOW:
                continue
            rxcui, rxaui, tty, term = row[0], row[7], row[12], row[14]
            if not rxcui:
                continue
            concepts[rxcui].add(tty)
            if rxaui:
                rxaui_to_rxcui[rxaui] = rxcui
            if tty not in ALIAS_TTYS or not term.strip():
                continue
            alias = {"rxcui": rxcui, "rxaui": rxaui, "tty": tty, "term": term.strip(),
                     "sab": row[11], "row_number": str(row_number)}
            aliases_by_concept[rxcui].append(alias)
            aliases_by_name[normalize_name(term)].append(alias)

    related: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    # RXNREL can use either CUI or AUI endpoints; resolve AUI values from RXNCONSO.
    rel_path = EXTERNAL / "RXNREL.RRF"
    with rel_path.open("r", encoding="utf-8", newline="") as stream:
        for row in csv.reader(stream, delimiter="|"):
            if len(row) < 9:
                continue
            rxcui_a = row[0] or rxaui_to_rxcui.get(row[1], "")
            rxcui_b = row[4] or rxaui_to_rxcui.get(row[5], "")
            relation = row[7] or row[3]
            if not rxcui_a or not rxcui_b or relation not in INGREDIENT_RELATIONS:
                continue
            evidence_id = row[8] or f"{rxcui_a}:{relation}:{rxcui_b}"
            related[rxcui_a].append((rxcui_b, relation, evidence_id))
            related[rxcui_b].append((rxcui_a, relation, evidence_id))
    return concepts, aliases_by_concept, aliases_by_name, related


def load_canonical_name_bridge() -> dict[str, set[str]]:
    """Bridge exact RxNorm ingredient names to already confirmed Phase 4.1 IDs."""
    crosswalk = read_csv(AUDIT / "final_identity_crosswalk.csv")
    entities = read_csv(INTEGRATED / "drug_entities.csv")
    entity_by_ddi = {row.get("ddinter_id", ""): row for row in entities if row.get("ddinter_id")}
    entity_by_db = {row.get("drugbank_id", ""): row for row in entities if row.get("drugbank_id")}
    bridge: dict[str, set[str]] = defaultdict(set)

    # Only use confirmed frozen mappings whose Phase 5 entity registry agrees.
    for row in crosswalk:
        if row.get("identity_status") != "CONFIRMED_IDENTITY":
            continue
        records = [entity_by_ddi.get(row.get("ddinter_id", "")), entity_by_db.get(row.get("drugbank_id", ""))]
        canonical_ids = {record.get("canonical_drug_id", "") for record in records if record}
        canonical_ids.discard("")
        if len(canonical_ids) != 1:
            continue
        canonical_id = next(iter(canonical_ids))
        for name in (row.get("ddinter_name", ""), row.get("drugbank_name", "")):
            if normalize_name(name):
                bridge[normalize_name(name)].add(canonical_id)
    return bridge


def ingredient_ids(rxcui: str, concepts: dict, related: dict) -> tuple[set[str], set[str]]:
    """Resolve one RxNorm concept only through explicit ingredient relations."""
    ttys = concepts.get(rxcui, set())
    evidence: set[str] = set()
    if "IN" in ttys:
        return {rxcui}, evidence

    # A precise ingredient/salt is reduced only through an explicit RxNorm ingredient-form edge.
    if "PIN" in ttys:
        active = set()
        for other, relation, evidence_id in related.get(rxcui, []):
            if relation in PIN_TO_INGREDIENT_RELATIONS and "IN" in concepts.get(other, set()):
                active.add(other)
                evidence.add(f"RXNREL:{evidence_id}:{relation}")
        return active, evidence

    # Brand/synonym concepts can map only when an explicit RxNorm relationship reaches an IN/PIN.
    ingredients: set[str] = set()
    for other, relation, evidence_id in related.get(rxcui, []):
        if relation not in INGREDIENT_RELATIONS:
            continue
        other_ttys = concepts.get(other, set())
        if "IN" in other_ttys:
            ingredients.add(other)
            evidence.add(f"RXNREL:{evidence_id}:{relation}")
        elif "PIN" in other_ttys:
            active, active_evidence = ingredient_ids(other, concepts, related)
            ingredients.update(active)
            evidence.update(active_evidence)
            evidence.add(f"RXNREL:{evidence_id}:{relation}")
    return ingredients, evidence


def resolve_alias(name: str, records: list[dict[str, str]], concepts: dict,
                  aliases_by_concept: dict, related: dict, canonical_bridge: dict) -> dict[str, str]:
    """Classify an exact string as uniquely resolved, ambiguous, or unresolved."""
    rxcuis = {row["rxcui"] for row in records}
    ingredients: set[str] = set()
    evidence_ids: set[str] = set()
    for rxcui in rxcuis:
        resolved, relation_evidence = ingredient_ids(rxcui, concepts, related)
        ingredients.update(resolved)
        evidence_ids.update(relation_evidence)
        evidence_ids.update(f"RXNCONSO:RXAUI={row['rxaui']}:{row['tty']}" for row in records if row["rxcui"] == rxcui and row["rxaui"])

    # A canonical bridge is available only from exact IN strings in the frozen crosswalk.
    canonical_ids: set[str] = set()
    for ingredient in ingredients:
        for row in aliases_by_concept.get(ingredient, []):
            if row["tty"] == "IN":
                canonical_ids.update(canonical_bridge.get(normalize_name(row["term"]), set()))

    missing_bridge = ingredients and any(
        not any(row["tty"] == "IN" and canonical_bridge.get(normalize_name(row["term"]))
                for row in aliases_by_concept.get(ingredient, []))
        for ingredient in ingredients
    )
    if len(ingredients) > 1 or len(canonical_ids) > 1:
        status, reason = "AMBIGUOUS", "MULTIPLE_EXACT_INGREDIENTS_OR_CANONICAL_IDENTITIES"
    elif not ingredients:
        status, reason = "UNRESOLVED", "NO_EXPLICIT_RXNORM_INGREDIENT_RELATION"
    elif missing_bridge or len(canonical_ids) != 1:
        status, reason = "UNRESOLVED", "NO_EXACT_PHASE4_CANONICAL_BRIDGE"
    else:
        status, reason = "RESOLVED", "EXACT_RXNORM_TERM_AND_PHASE4_CANONICAL_BRIDGE"

    matched_strings = sorted({row["term"] for row in records})
    return {
        "normalized_name": normalize_name(name),
        "matched_string": " || ".join(matched_strings),
        "term_types": " || ".join(sorted({row["tty"] for row in records})),
        "rxcui_ids": " || ".join(sorted(rxcuis)),
        "ingredient_rxcui_ids": " || ".join(sorted(ingredients)),
        "canonical_drug_ids": " || ".join(sorted(canonical_ids)) if status == "RESOLVED" else "",
        "resolution_status": status,
        "reason": reason,
        "source_id": SOURCE_ID,
        "source_record_ids": " || ".join(sorted(evidence_ids)),
    }


def build_lookup() -> list[dict[str, str]]:
    """Build one deterministic exact lookup row per normalized source term."""
    concepts, aliases_by_concept, aliases_by_name, related = load_rxnorm()
    canonical_bridge = load_canonical_name_bridge()
    rows = []
    for normalized in sorted(aliases_by_name):
        group = aliases_by_name[normalized]
        row = resolve_alias(group[0]["term"], group, concepts, aliases_by_concept, related, canonical_bridge)
        rows.append(row)
    return rows


def write_test_outputs(lookup_path: Path) -> tuple[list[dict], list[dict]]:
    """Resolve the independently sourced FDA name list and review prior unresolved IDs."""
    resolver = IdentityResolverV2(lookup_path)
    test_names = read_csv(NAME_LIST)
    results = []
    for row in test_names:
        resolved = resolver.resolve(row["input_name"])
        results.append({**row, **{key: str(value) for key, value in resolved.items() if key != "input"}})

    legacy = read_csv(AUDIT / "final_identity_unresolved.csv")
    legacy_results = []
    for row in legacy:
        left = resolver.resolve(row.get("ddinter_name", ""))
        right = resolver.resolve(row.get("drugbank_name", ""))
        same_canonical = (left.get("status") == "RESOLVED" and right.get("status") == "RESOLVED"
                          and left.get("canonical_drug_id") == right.get("canonical_drug_id"))
        legacy_results.append({
            "mapping_id": row.get("mapping_id", ""),
            "ddinter_name": row.get("ddinter_name", ""),
            "drugbank_name": row.get("drugbank_name", ""),
            "phase4_1_status": "UNRESOLVED",
            "rxnorm_v2_ddinter_status": left.get("status", "UNRESOLVED"),
            "rxnorm_v2_drugbank_status": right.get("status", "UNRESOLVED"),
            "rxnorm_v2_canonical_id": left.get("canonical_drug_id", "") if same_canonical else "",
            "v2_resolution_change": "RESOLVED_BY_EXACT_RXNORM_BRIDGE" if same_canonical else "REMAINS_UNRESOLVED",
            "ddinter_reason": left.get("reason", ""),
            "drugbank_reason": right.get("reason", ""),
        })
    return results, legacy_results


def main() -> None:
    """Build isolated v2 lookup, suggestions, coverage report, and hashes."""
    lookup = build_lookup()
    OUT.mkdir(parents=True, exist_ok=True)
    lookup_path = OUT / "identity_lookup.csv"
    lookup_fields = ["normalized_name", "matched_string", "term_types", "rxcui_ids", "ingredient_rxcui_ids",
                     "canonical_drug_ids", "resolution_status", "reason", "source_id", "source_record_ids"]
    write_csv(lookup_path, lookup, lookup_fields)
    resolver = IdentityResolverV2(lookup_path)

    # Emit exact-name autocomplete data only for uniquely bridged canonical identities.
    suggestions = []
    for row in lookup:
        if row["resolution_status"] == "RESOLVED":
            suggestions.append({key: row[key] for key in lookup_fields})
    suggestion_path = OUT / "identity_suggestions.csv"
    write_csv(suggestion_path, suggestions, lookup_fields)

    # Test names come from FDA table rows; identities are resolved only against RxNorm.
    test_results, legacy_results = write_test_outputs(lookup_path)
    test_fields = ["input_name", "source_id", "source_record_ids", "source_url", "normalized_input", "matched_string",
                   "canonical_drug_id", "status", "reason", "rxnorm_concept_ids", "ingredient_rxcui_ids", "term_types"]
    test_path = OUT / "identity_fda_test_results.csv"
    write_csv(test_path, test_results, test_fields)
    legacy_path = OUT / "identity_legacy_unresolved_review.csv"
    legacy_fields = ["mapping_id", "ddinter_name", "drugbank_name", "phase4_1_status", "rxnorm_v2_ddinter_status",
                     "rxnorm_v2_drugbank_status", "rxnorm_v2_canonical_id", "v2_resolution_change", "ddinter_reason", "drugbank_reason"]
    write_csv(legacy_path, legacy_results, legacy_fields)

    # Summarize the test list and report only counts derived from those output rows.
    from collections import Counter
    counts = Counter(row["status"] for row in test_results)
    unresolved_rate = counts.get("UNRESOLVED", 0) / len(test_results) if test_results else 0.0
    summary_rows = [
        {"metric": "fda_name_list_count", "value": len(test_results)},
        {"metric": "resolved_count", "value": counts.get("RESOLVED", 0)},
        {"metric": "ambiguous_count", "value": counts.get("AMBIGUOUS", 0)},
        {"metric": "unresolved_count", "value": counts.get("UNRESOLVED", 0)},
        {"metric": "unresolved_rate", "value": f"{unresolved_rate:.8f}"},
        {"metric": "lookup_alias_count", "value": len(lookup)},
        {"metric": "suggestion_alias_count", "value": len(suggestions)},
        {"metric": "prior_phase4_1_unresolved_count", "value": len(legacy_results)},
        {"metric": "prior_unresolved_now_exactly_resolved_count", "value": sum(r["v2_resolution_change"] == "RESOLVED_BY_EXACT_RXNORM_BRIDGE" for r in legacy_results)},
    ]
    summary_path = OUT / "identity_summary.csv"
    write_csv(summary_path, summary_rows, ["metric", "value"])
    report = (
        "# GBDIRSS v2 — M2 exact identity resolution\n\n"
        f"FDA test-list names: {len(test_results)}. Resolved: {counts.get('RESOLVED', 0)}; "
        f"ambiguous: {counts.get('AMBIGUOUS', 0)}; unresolved: {counts.get('UNRESOLVED', 0)} "
        f"(unresolved rate {unresolved_rate:.2%}).\n\n"
        f"Exact aliases indexed: {len(lookup)}; unique canonical suggestions: {len(suggestions)}. "
        f"Of the {len(legacy_results)} Phase 4.1 unresolved rows, "
        f"{sum(r['v2_resolution_change'] == 'RESOLVED_BY_EXACT_RXNORM_BRIDGE' for r in legacy_results)} "
        "were resolved by exact RxNorm plus frozen canonical-bridge evidence. Frozen crosswalk files were not edited.\n\n"
        "Matching applies Unicode NFC, case-folding, and whitespace normalization only. Brand, synonym, and salt mapping is accepted only through exact RXNCONSO terms plus explicit RXNREL ingredient relationships. Multiple exact ingredients/canonical IDs abstain as AMBIGUOUS; missing bridge evidence stays UNRESOLVED. The FDA table is illustrative, not comprehensive, and is used only as a sourced identity-name evaluation list.\n\n"
        "Run `python -B scripts/build_name_list_from_fda.py` to regenerate the independent name list from the captured FDA page, then `python -B scripts/build_identity.py` to reproduce these artifacts.\n"
    )
    (OUT / "identity_report.md").write_text(report, encoding="utf-8")

    # Hash generated outputs after every report and table has been written.
    outputs = sorted(p for p in OUT.iterdir() if p.is_file() and p.name != "identity_build_manifest.csv")
    manifest = [{"artifact": p.name, "sha256": sha256(p), "bytes": p.stat().st_size} for p in outputs]
    write_csv(OUT / "identity_build_manifest.csv", manifest, ["artifact", "sha256", "bytes"])
    print(json.dumps({"test_names": len(test_results), "resolved": counts.get("RESOLVED", 0),
                      "ambiguous": counts.get("AMBIGUOUS", 0), "unresolved": counts.get("UNRESOLVED", 0),
                      "lookup_aliases": len(lookup), "suggestions": len(suggestions),
                      "legacy_unresolved_resolved": sum(r["v2_resolution_change"] == "RESOLVED_BY_EXACT_RXNORM_BRIDGE" for r in legacy_results),
                      "output_files": len(outputs)}, sort_keys=True))


if __name__ == "__main__":
    main()
