#!/usr/bin/env python3
"""Deterministic Phase 8 regimen-level DDI evidence aggregation.

This engine reports evidence burden and ranking, not patient harm probability.
Identity resolution is exact-name-only against the frozen Phase 4.1 artifacts.
Phase 7 scores are joined from persisted pair-holdout seed-2026 test outputs;
no model is trained and no score is generated for a missing/unusable pair.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import sys
import unicodedata
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "datasets"
OUT = DATA / "regimen"
IDENTITY = DATA / "audit" / "final_identity_crosswalk.csv"
UNRESOLVED = DATA / "audit" / "final_identity_unresolved.csv"
INTEGRATED = DATA / "integrated"
MODEL = DATA / "modeling"
MODEL_NAME = "HistGradientBoosting"
MODEL_SEED = "2026"
SEVERITY_RANK = {"Major": 0, "Moderate": 1, "Minor": 2, "Unknown": 3}
SEVERITY_OUTPUT = {"Major": "OBSERVED_MAJOR", "Moderate": "OBSERVED_MODERATE",
                   "Minor": "OBSERVED_MINOR", "Unknown": "OBSERVED_UNKNOWN"}
PROTECTED_DIRS = ("audit", "integrated", "graph", "modeling", "ddinter2.0", "drugbank", "rxnorm")

PHASE5_FILES = (
    "canonical_ddi_relationships.csv", "evidence_view.csv",
    "drug_entities.csv", "drugbank_interactions.csv",
    "drug_targets.csv", "drugbank_mechanisms.csv",
    "unresolved_identity_links.csv",
)
PHASE7_FILES = (
    "test_predictions.csv", "seed_results.csv",
    "model_results.csv", "model_benchmark_report.md", "feature_importance.csv",
    "experiment_manifest.csv",
)
OUTPUT_FILES = (
    "pairwise_regimen_results.csv", "regimen_summary.csv",
    "regimen_examples.csv", "test_cases.csv",
    "validation_report.md", "regimen_engine_report.md",
    "source_integrity.csv", "build_manifest.csv",
)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, rows: list[dict], fields: list[str] | None = None) -> None:
    if fields is None:
        fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def protected_hashes() -> dict[str, str]:
    paths: list[Path] = []
    transient_names = {"__pycache__", "_runtime", "_verify_previous"}
    for name in PROTECTED_DIRS:
        folder = DATA / name
        if folder.exists():
            paths.extend(p for p in folder.rglob("*") if p.is_file()
                         and not any(part in transient_names for part in p.relative_to(folder).parts))
    return {p.relative_to(ROOT).as_posix(): sha256_file(p)
            for p in sorted(set(paths), key=lambda x: x.as_posix().casefold())}


def normalize_name(value: str) -> str:
    # Exact normalization only; no stemming, edit distance, synonyms or fuzzy matching.
    value = unicodedata.normalize("NFC", value).strip().casefold()
    return " ".join(value.split())


def canonical_pair_key(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a < b else (b, a)


def phase5_pair_id(a: str, b: str) -> str:
    low, high = canonical_pair_key(a, b)
    return "P5P" + hashlib.sha256((low + "\x1f" + high).encode("utf-8")).hexdigest()


@dataclass
class ReferenceData:
    confirmed_aliases: dict[str, list[dict]]
    unresolved_aliases: dict[str, list[dict]]
    entities: dict[str, dict]
    evidence: dict[tuple[str, str], dict]
    phase7_predictions: dict[tuple[str, str], dict]
    phase6_features: dict[tuple[str, str], dict]
    source_records: dict[str, list[dict]]


def load_reference() -> ReferenceData:
    crosswalk = read_csv(IDENTITY)
    unresolved_rows = read_csv(UNRESOLVED)
    entity_rows = read_csv(INTEGRATED / "drug_entities.csv")
    entity_by_ddi = {r["ddinter_id"]: r for r in entity_rows if r.get("ddinter_id")}
    entity_by_db = {r["drugbank_id"]: r for r in entity_rows if r.get("drugbank_id")}
    entities = {r["canonical_drug_id"]: r for r in entity_rows}

    confirmed_aliases: dict[str, list[dict]] = defaultdict(list)
    for row in crosswalk:
        if row.get("identity_status") != "CONFIRMED_IDENTITY":
            continue
        ddi_entity = entity_by_ddi.get(row.get("ddinter_id", ""))
        db_entity = entity_by_db.get(row.get("drugbank_id", ""))
        canonical_ids = {x["canonical_drug_id"] for x in (ddi_entity, db_entity) if x}
        # Require the frozen mapping and Phase 5 entity registry to agree; do not infer a mapping.
        if len(canonical_ids) != 1:
            continue
        canonical_id = next(iter(canonical_ids))
        alias = {"canonical_drug_id": canonical_id,
                 "ddinter_id": row.get("ddinter_id", ""),
                 "drugbank_id": row.get("drugbank_id", ""),
                 "ddinter_name": row.get("ddinter_name", ""),
                 "drugbank_name": row.get("drugbank_name", ""),
                 "mapping_id": row.get("mapping_id", "")}
        for name in (alias["ddinter_name"], alias["drugbank_name"]):
            if normalize_name(name):
                confirmed_aliases[normalize_name(name)].append(alias)

    unresolved_aliases: dict[str, list[dict]] = defaultdict(list)
    for row in unresolved_rows:
        alias = {"mapping_id": row.get("mapping_id", ""),
                 "ddinter_id": row.get("ddinter_id", ""),
                 "drugbank_id": row.get("drugbank_id", ""),
                 "ddinter_name": row.get("ddinter_name", ""),
                 "drugbank_name": row.get("drugbank_name", ""),
                 "reason_unresolved": row.get("reason_unresolved", "")}
        for name in (alias["ddinter_name"], alias["drugbank_name"]):
            if normalize_name(name):
                unresolved_aliases[normalize_name(name)].append(alias)

    evidence_view = {canonical_pair_key(r["canonical_drug_a"], r["canonical_drug_b"]): r
                     for r in read_csv(INTEGRATED / "evidence_view.csv")}
    canonical_rows = read_csv(INTEGRATED / "canonical_ddi_relationships.csv")
    evidence = {canonical_pair_key(r["canonical_drug_a"], r["canonical_drug_b"]):
                {**r, **evidence_view.get(canonical_pair_key(r["canonical_drug_a"], r["canonical_drug_b"]), {})}
                for r in canonical_rows}

    # Preserve all DrugBank descriptions and record references, grouped by pair.
    interaction_rows: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in read_csv(INTEGRATED / "drugbank_interactions.csv"):
        interaction_rows[canonical_pair_key(row["canonical_drug_a"], row["canonical_drug_b"])].append(row)
    for pair, rec in evidence.items():
        interactions = interaction_rows.get(pair, [])
        if interactions:
            rec["drugbank_interaction_evidence"] = " || ".join(sorted({r["interaction_description"] for r in interactions if r.get("interaction_description")}))
            rec["drugbank_interaction_record_ids"] = " || ".join(sorted({r["source_record_ids"] for r in interactions if r.get("source_record_ids")}))
            rec["drugbank_interaction_provenance"] = " || ".join(sorted({r["provenance"] for r in interactions if r.get("provenance")}))

    predictions: dict[tuple[str, str], dict] = {}
    with (MODEL / "test_predictions.csv").open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            if (row.get("split_strategy") == "PAIR_HOLDOUT" and row.get("seed") == MODEL_SEED
                    and row.get("model") == MODEL_NAME and row.get("split") == "test"):
                pair = canonical_pair_key(row["drug_a"], row["drug_b"])
                predictions[pair] = row

    features: dict[tuple[str, str], dict] = {}
    with (DATA / "graph" / "prediction_dataset.csv").open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("split_strategy") == "PAIR_HOLDOUT" and row.get("split_seed") == MODEL_SEED and row.get("split") == "test":
                pair = canonical_pair_key(row["drug_a"], row["drug_b"])
                features[pair] = row

    source_records = {
        "phase5_drug_targets": read_csv(INTEGRATED / "drug_targets.csv"),
        "phase5_drugbank_mechanisms": read_csv(INTEGRATED / "drugbank_mechanisms.csv"),
        "phase5_unresolved_identity_links": read_csv(INTEGRATED / "unresolved_identity_links.csv"),
    }
    return ReferenceData(dict(confirmed_aliases), dict(unresolved_aliases), entities,
                         evidence, predictions, features, source_records)


def resolve_input(name: str, ref: ReferenceData) -> dict:
    normalized = normalize_name(name)
    unresolved = ref.unresolved_aliases.get(normalized, [])
    confirmed = ref.confirmed_aliases.get(normalized, [])
    # An exact unresolved source name always remains unresolved, even if another alias collides.
    if unresolved:
        ids = sorted({f"DDInter:{r['ddinter_id']}" for r in unresolved if r.get("ddinter_id")}
                     | {f"DrugBank:{r['drugbank_id']}" for r in unresolved if r.get("drugbank_id")})
        return {"identity_status": "UNRESOLVED", "canonical_drug_id": "",
                "source_identity_ids": " || ".join(ids), "mapping_id": " || ".join(sorted({r["mapping_id"] for r in unresolved})),
                "resolved_display_name": "", "resolution_note": "Exact name is listed in Phase 4.1 unresolved identities.",
                "unresolved_reason": " || ".join(sorted({r.get("reason_unresolved", "") for r in unresolved if r.get("reason_unresolved")}))}
    canonical_ids = {r["canonical_drug_id"] for r in confirmed}
    if len(canonical_ids) == 1:
        canonical_id = next(iter(canonical_ids))
        matching = [r for r in confirmed if r["canonical_drug_id"] == canonical_id]
        sources = sorted({f"DDInter:{r['ddinter_id']}" for r in matching if r.get("ddinter_id")}
                         | {f"DrugBank:{r['drugbank_id']}" for r in matching if r.get("drugbank_id")})
        entity = ref.entities[canonical_id]
        return {"identity_status": "RESOLVED", "canonical_drug_id": canonical_id,
                "source_identity_ids": " || ".join(sources),
                "mapping_id": " || ".join(sorted({r["mapping_id"] for r in matching})),
                "resolved_display_name": entity.get("ddinter_name", ""), "resolution_note": "Exact normalized name match in frozen Phase 4.1 crosswalk.",
                "unresolved_reason": ""}
    note = "No exact Phase 4.1 name match." if not confirmed else "Exact alias maps to multiple canonical identities; left unresolved."
    return {"identity_status": "UNRESOLVED", "canonical_drug_id": "",
            "source_identity_ids": "", "mapping_id": "", "resolved_display_name": "", "resolution_note": note,
            "unresolved_reason": ""}


def make_endpoint(index: int, raw_name: str, resolved: dict) -> dict:
    if resolved["identity_status"] == "RESOLVED":
        key = "C:" + resolved["canonical_drug_id"]
    else:
        key = "U:" + normalize_name(raw_name)
    return {"input_index": index, "original_name": raw_name, "normalized_name": normalize_name(raw_name),
            **resolved, "endpoint_key": key}


def regimen_digest(endpoints: list[dict]) -> str:
    tokens = sorted(ep["endpoint_key"] for ep in endpoints)
    return "R8" + hashlib.sha256("\x1f".join(tokens).encode("utf-8")).hexdigest()[:24]


def stable_pair_id(regimen_id: str, left: dict, right: dict) -> str:
    raw = "\x1f".join((regimen_id, left["endpoint_key"], right["endpoint_key"]))
    return "R8P" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:28]


def classify_evidence(pair: tuple[str, str] | None, a: dict, b: dict, ref: ReferenceData) -> tuple[dict, dict | None]:
    blank = {"canonical_pair_id": "", "ddinter_present": "false", "ddinter_severity": "",
             "ddinter_severities_observed": "", "ddinter_evidence_note": "",
             "drugbank_present": "false", "drugbank_evidence": "",
             "ddinter_occurrence_count": "0", "drugbank_interaction_evidence_count": "0",
             "severity_conflict_flag": "false", "phase5_unresolved_identity_flag": "false",
             "phase5_evidence_status": "",
             "drugbank_interaction_record_ids": "", "drugbank_target_context_refs": "",
             "drugbank_mechanism_context_refs": "", "evidence_provenance": ""}
    if pair is None:
        return {**blank, "identity_status": "IDENTITY_UNRESOLVED", "ddi_evidence_status": "IDENTITY_UNRESOLVED"}, None
    rec = ref.evidence.get(pair)
    if not rec:
        return {**blank, "identity_status": "RESOLVED", "ddi_evidence_status": "NO_RECORDED_DDI_EVIDENCE"}, None
    unresolved_flag = rec.get("unresolved_identity_flag", "false").lower() == "true"
    if unresolved_flag:
        result = {**blank, "canonical_pair_id": rec.get("canonical_pair_id", ""),
                  "identity_status": "IDENTITY_UNRESOLVED", "ddi_evidence_status": "IDENTITY_UNRESOLVED",
                  "phase5_unresolved_identity_flag": "true",
                  "phase5_evidence_status": rec.get("evidence_status", ""),
                  "evidence_provenance": rec.get("provenance", "")}
        return result, rec
    ddinter = rec.get("ddinter_present", "false").lower() == "true"
    drugbank = rec.get("drugbank_present", "false").lower() == "true"
    severity = (rec.get("ddinter_severity", "") or "").strip().title() if ddinter else ""
    if ddinter:
        status = SEVERITY_OUTPUT.get(severity, "OBSERVED_UNKNOWN")
        if status == "OBSERVED_UNKNOWN":
            severity = "Unknown"
    elif drugbank:
        status = "DRUGBANK_SUPPORTED_ONLY"
    else:
        status = "NO_RECORDED_DDI_EVIDENCE"
    evidence_note = rec.get("ddinter_evidence", "")
    db_note = rec.get("drugbank_interaction_evidence", "")
    if drugbank and not db_note:
        db_note = "DrugBank relationship is recorded; no description text was present in the evidence view."
    result = {"canonical_pair_id": rec.get("canonical_pair_id", ""),
              "identity_status": "RESOLVED", "ddi_evidence_status": status,
              "ddinter_present": str(ddinter).lower(), "ddinter_severity": severity,
              "ddinter_severities_observed": rec.get("ddinter_severities_observed", ""),
              "ddinter_evidence_note": evidence_note,
              "ddinter_occurrence_count": rec.get("ddinter_occurrence_count", "0"),
              "drugbank_present": str(drugbank).lower(), "drugbank_evidence": db_note,
              "drugbank_interaction_evidence_count": rec.get("drugbank_interaction_evidence_count", "0"),
              "severity_conflict_flag": rec.get("severity_conflict_flag", "false"),
              "phase5_unresolved_identity_flag": rec.get("unresolved_identity_flag", "false"),
              "phase5_evidence_status": rec.get("evidence_status", ""),
              "drugbank_interaction_record_ids": rec.get("drugbank_interaction_record_ids", ""),
              "drugbank_target_context_refs": rec.get("drugbank_target_context_refs", ""),
              "drugbank_mechanism_context_refs": rec.get("drugbank_mechanism_context_refs", ""),
              "evidence_provenance": " || ".join(sorted({x for x in (
                  rec.get("provenance", ""), rec.get("evidence_sources", ""),
                  rec.get("drugbank_interaction_provenance", "")) if x}))}
    return result, rec


def generate_pairs(inputs: list[str], ref: ReferenceData) -> tuple[dict, list[dict], list[dict], list[dict]]:
    input_rows: list[dict] = []
    endpoints: list[dict] = []
    seen_normalized: set[str] = set()
    seen_canonical: dict[str, int] = {}
    duplicate_rows: list[dict] = []
    for i, raw in enumerate(inputs, 1):
        resolved = resolve_input(raw, ref)
        ep = make_endpoint(i, raw, resolved)
        duplicate_status = ""
        if ep["normalized_name"] in seen_normalized:
            duplicate_status = "DUPLICATE_INPUT_NAME"
        seen_normalized.add(ep["normalized_name"])
        cid = ep["canonical_drug_id"]
        if cid and cid in seen_canonical:
            duplicate_status = "DUPLICATE_CANONICAL_DRUG"
        input_rows.append({"input_index": i, "original_user_name": raw,
                           "normalized_name": ep["normalized_name"],
                           "identity_status": ep["identity_status"],
                           "canonical_drug_id": cid,
                           "resolved_display_name": ep["resolved_display_name"],
                           "source_identity_ids": ep["source_identity_ids"],
                           "mapping_id": ep["mapping_id"],
                           "unresolved_reason": ep.get("unresolved_reason", ""),
                           "input_issue": duplicate_status,
                           "resolution_note": ep["resolution_note"]})
        if duplicate_status:
            duplicate_rows.append({"input_index": i, "original_user_name": raw,
                                   "canonical_drug_id": cid, "issue": duplicate_status,
                                   "duplicate_of_input_index": seen_canonical.get(cid, "") if cid else ""})
            continue
        endpoints.append(ep)
        if cid:
            seen_canonical[cid] = i

    raw_count = len(inputs)
    errors = []
    if raw_count < 2 or raw_count > 5:
        errors.append("INPUT_COUNT_MUST_BE_2_TO_5")
    if any(not normalize_name(x) for x in inputs):
        errors.append("EMPTY_MEDICINE_NAME")
    if len(endpoints) < 2:
        errors.append("FEWER_THAN_TWO_UNIQUE_EFFECTIVE_MEDICINES")
    rid = regimen_digest(endpoints) if endpoints else "R8" + hashlib.sha256(b"EMPTY").hexdigest()[:24]
    candidates = []
    if not errors:
        ordered = sorted(endpoints, key=lambda ep: (ep["endpoint_key"], ep["input_index"]))
        for a, b in itertools.combinations(ordered, 2):
            pair = canonical_pair_key(a["canonical_drug_id"], b["canonical_drug_id"]) if a["canonical_drug_id"] and b["canonical_drug_id"] else None
            candidates.append((a, b, pair))
    pair_rows = []
    feature_lookup = Counter()
    for a, b, pair in candidates:
        classification, rec = classify_evidence(pair, a, b, ref)
        pid = classification.get("canonical_pair_id", "")
        model_rec = ref.phase7_predictions.get(pair) if pair else None
        feature_rec = ref.phase6_features.get(pair) if pair else None
        availability = feature_rec.get("feature_availability", "") if feature_rec else ""
        feature_lookup[availability or "NO_PHASE6_FEATURE_ROW"] += 1
        # Require a persisted seed-2026 pair-holdout test prediction and fully seen topology.
        valid_model = (model_rec is not None and availability == "BOTH_ENDPOINTS_SEEN"
                       and classification["ddi_evidence_status"] != "IDENTITY_UNRESOLVED")
        model_status = "MODEL_AVAILABLE" if valid_model else "MODEL_UNAVAILABLE"
        model_score = model_rec.get("prediction_score", "") if valid_model else ""
        evidence_status = classification["ddi_evidence_status"]
        if evidence_status in SEVERITY_OUTPUT.values():
            category_rank = SEVERITY_RANK.get(classification["ddinter_severity"], 3)
        elif evidence_status == "DRUGBANK_SUPPORTED_ONLY":
            category_rank = 4
        elif evidence_status == "NO_RECORDED_DDI_EVIDENCE":
            category_rank = 5
        else:
            category_rank = 6
        row = {"regimen_id": rid, "pair_id": stable_pair_id(rid, a, b),
               "canonical_pair_id": classification.get("canonical_pair_id", ""),
               "input_drug_a": a["original_name"], "input_drug_b": b["original_name"],
               "input_index_a": a["input_index"], "input_index_b": b["input_index"],
               "canonical_drug_a": a["canonical_drug_id"], "canonical_drug_b": b["canonical_drug_id"],
               "source_identity_ids_a": a["source_identity_ids"], "source_identity_ids_b": b["source_identity_ids"],
               "identity_resolution_note_a": a.get("unresolved_reason", "") or a["resolution_note"],
               "identity_resolution_note_b": b.get("unresolved_reason", "") or b["resolution_note"],
               "identity_status": classification["identity_status"],
               "ddi_evidence_status": evidence_status,
               "ddinter_present": classification.get("ddinter_present", "false"),
               "ddinter_severity": classification.get("ddinter_severity", ""),
               "ddinter_severities_observed": classification.get("ddinter_severities_observed", ""),
               "ddinter_evidence_note": classification.get("ddinter_evidence_note", ""),
               "drugbank_present": classification.get("drugbank_present", "false"),
               "drugbank_evidence": classification.get("drugbank_evidence", ""),
               "drugbank_interaction_record_ids": classification.get("drugbank_interaction_record_ids", ""),
               "drugbank_target_context_refs": classification.get("drugbank_target_context_refs", ""),
               "drugbank_mechanism_context_refs": classification.get("drugbank_mechanism_context_refs", ""),
               "evidence_provenance": classification.get("evidence_provenance", ""),
               "model_status": model_status, "model_score": model_score,
               "model_score_semantics": "ranking score; not a clinical probability" if valid_model else "unavailable; no score",
               "model_name": MODEL_NAME, "model_seed": MODEL_SEED,
               "model_split_strategy": "PAIR_HOLDOUT" if valid_model else "",
               "feature_availability": availability,
               "model_feature_availability": availability,
               "model_example_id": model_rec.get("example_id", "") if valid_model else "",
               "model_provenance": model_rec.get("provenance", "") if valid_model else "",
               "_category_rank": category_rank}
        pair_rows.append(row)

    pair_rows.sort(key=lambda r: (r["_category_rank"],
                                  -(float(r["model_score"]) if r["model_score"] else -1.0),
                                  r["canonical_pair_id"] or r["pair_id"], r["pair_id"]))
    for rank, row in enumerate(pair_rows, 1):
        row["evidence_priority_rank"] = rank
        row.pop("_category_rank", None)
    summary = summarize_regimen(rid, inputs, input_rows, endpoints, duplicate_rows, pair_rows, errors, feature_lookup)
    return summary, pair_rows, input_rows, duplicate_rows


def summarize_regimen(rid: str, inputs: list[str], input_rows: list[dict], endpoints: list[dict],
                      duplicate_rows: list[dict], pairs: list[dict], errors: list[str],
                      feature_lookup: Counter | None = None) -> dict:
    total_pairs = len(pairs)
    unresolved_pairs = sum(r["ddi_evidence_status"] == "IDENTITY_UNRESOLVED" for r in pairs)
    resolvable_pairs = total_pairs - unresolved_pairs
    ddinter_pairs = [r for r in pairs if r["ddinter_present"] == "true" and r["ddi_evidence_status"] != "IDENTITY_UNRESOLVED"]
    db_only = [r for r in pairs if r["ddi_evidence_status"] == "DRUGBANK_SUPPORTED_ONLY"]
    no_record = [r for r in pairs if r["ddi_evidence_status"] == "NO_RECORDED_DDI_EVIDENCE"]
    supported = len(ddinter_pairs) + len(db_only)
    counts = Counter(r["ddinter_severity"] for r in ddinter_pairs)
    highest = next((s for s in ("Major", "Moderate", "Minor", "Unknown") if counts[s]), "None")
    # The observed interaction network includes DDInter and DrugBank-only supported edges.
    degrees = Counter()
    adjacency: dict[str, set[str]] = defaultdict(set)
    for r in pairs:
        if r["ddi_evidence_status"] in set(SEVERITY_OUTPUT.values()) | {"DRUGBANK_SUPPORTED_ONLY"}:
            a, b = r["canonical_drug_a"], r["canonical_drug_b"]
            if a and b:
                adjacency[a].add(b); adjacency[b].add(a)
                degrees[a] += 1; degrees[b] += 1
    active = set(degrees)
    component_sizes = []
    unseen = set(active)
    while unseen:
        start = min(unseen); unseen.remove(start); q = [start]; size = 0
        while q:
            u = q.pop(); size += 1
            for v in sorted(adjacency[u]):
                if v in unseen:
                    unseen.remove(v); q.append(v)
        component_sizes.append(size)
    max_degree = max(degrees.values(), default=0)
    max_nodes = sorted(n for n, d in degrees.items() if d == max_degree) if max_degree else []
    central_nodes = max_nodes if max_degree >= 2 and len(max_nodes) == 1 else []
    network_edge_count = len(ddinter_pairs) + len(db_only)
    concentration = (max_degree / network_edge_count) if network_edge_count else ""
    available_model = sum(r["model_status"] == "MODEL_AVAILABLE" for r in pairs)
    profile = (f"{counts['Major']} Major; {counts['Moderate']} Moderate; {counts['Minor']} Minor; "
               f"{counts['Unknown']} Unknown DDInter pairs; {len(db_only)} DrugBank-only; "
               f"{len(no_record)} pairs with no recorded evidence; {unresolved_pairs} unresolved pairs.")
    profile_class = ("INVALID_INPUT" if errors else "INSUFFICIENT_EVIDENCE"
                    if supported == 0 else "EVIDENCE_PROFILE_ONLY")
    input_lookup = {r["canonical_drug_id"]: r["resolved_display_name"] for r in input_rows if r.get("canonical_drug_id")}
    central_names = [input_lookup.get(n, n) for n in central_nodes]
    all_supported_density = supported / resolvable_pairs if resolvable_pairs else ""
    ddinter_density = len(ddinter_pairs) / resolvable_pairs if resolvable_pairs else ""
    evidence_coverage = supported / resolvable_pairs if resolvable_pairs else ""
    model_mean = (sum(float(r["model_score"]) for r in pairs if r["model_status"] == "MODEL_AVAILABLE") / available_model) if available_model else ""
    highest_degree = " || ".join(f"{input_lookup.get(n,n)} (degree={degrees[n]})" for n in central_nodes)
    duplicate_text = json.dumps(duplicate_rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    resolved_names = sorted({e["resolved_display_name"] for e in endpoints if e["identity_status"] == "RESOLVED"})
    summary_text = (f"Input medicines: {', '.join(inputs)}. Resolved medicines: {', '.join(resolved_names) or 'none'}; "
                    f"total pairs: {total_pairs}; DDInter-observed interactions: {len(ddinter_pairs)}; "
                    f"severity Major/Moderate/Minor/Unknown: {counts['Major']}/{counts['Moderate']}/{counts['Minor']}/{counts['Unknown']}; "
                    f"highest observed severity: {highest}; DrugBank-only pairs: {len(db_only)}; "
                    f"no-record pairs: {len(no_record)}; evidence coverage: {evidence_coverage if evidence_coverage != '' else 'undefined'} "
                    f"({supported}/{resolvable_pairs} resolvable pairs); model support: {available_model}/{total_pairs}; "
                    f"model unavailable: {total_pairs-available_model}; DDInter interaction density: {ddinter_density if ddinter_density != '' else 'undefined'}; "
                    f"interacting drugs: {len(active)}; maximum interaction degree: {max_degree}; "
                    f"largest interacting cluster: {max(component_sizes, default=0)}; central interaction node: {highest_degree or 'none'}; "
                    f"unresolved identities/pairs: {sum(r['identity_status']=='UNRESOLVED' for r in input_rows)}/{unresolved_pairs}. "
                    "This evidence profile is not a clinical harm probability; no-record and unavailable statuses do not imply safety.")
    return {
        "regimen_id": rid, "validation_status": "INVALID" if errors else "VALID",
        "validation_errors": " || ".join(errors), "input_medicine_count": len(inputs),
        "effective_unique_medicine_count": len(endpoints),
        "resolved_unique_medicine_count": sum(e["identity_status"] == "RESOLVED" for e in endpoints),
        "unresolved_input_count": sum(r["identity_status"] == "UNRESOLVED" for r in input_rows),
        "duplicate_canonical_count": sum(r["issue"] == "DUPLICATE_CANONICAL_DRUG" for r in duplicate_rows),
        "duplicate_input_details": duplicate_text,
        "total_pairs": total_pairs, "total_resolvable_pairs": resolvable_pairs,
        "observed_interaction_pairs": len(ddinter_pairs), "ddinter_observed_pairs": len(ddinter_pairs),
        "all_source_supported_pairs": supported,
        "major_pairs": counts["Major"], "moderate_pairs": counts["Moderate"],
        "minor_pairs": counts["Minor"], "unknown_severity_pairs": counts["Unknown"],
        "drugbank_only_pairs": len(db_only), "no_recorded_evidence_pairs": len(no_record),
        "unresolved_pairs": unresolved_pairs, "evidence_coverage": evidence_coverage,
        "evidence_coverage_numerator": supported,
        "evidence_coverage_denominator": resolvable_pairs,
        "evidence_uncertainty_profile": json.dumps({"unknown_severity_pairs": counts["Unknown"],
            "no_recorded_evidence_pairs": len(no_record), "unresolved_pairs": unresolved_pairs,
            "model_unavailable_pairs": total_pairs-available_model}, sort_keys=True, separators=(",", ":")),
        "interaction_density": ddinter_density,
        "interaction_density_numerator": len(ddinter_pairs),
        "interaction_density_denominator": resolvable_pairs,
        "all_source_interaction_density": all_supported_density,
        "highest_observed_severity": highest,
        "interacting_drug_count": len(active), "maximum_interaction_degree": max_degree,
        "interaction_concentration": concentration,
        "interaction_concentration_status": "CENTRALIZED_AROUND_ONE_NODE" if central_nodes else "DISTRIBUTED_OR_NO_UNIQUE_HUB",
        "central_interaction_node": highest_degree,
        "central_interaction_degree": max_degree if central_nodes else "",
        "central_interaction_partner_count": max_degree if central_nodes else "",
        "central_interaction_node_ids": " || ".join(central_nodes),
        "connected_components_with_observed_edges": len(component_sizes),
        "largest_interacting_cluster_drug_count": max(component_sizes, default=0),
        "model_supported_pair_count": available_model,
        "model_unavailable_pair_count": total_pairs - available_model,
        "model_support_denominator": total_pairs,
        "model_support_fraction": available_model / total_pairs if total_pairs else "",
        "mean_available_model_score_descriptive_only": model_mean,
        "regimen_profile_status": profile_class, "evidence_profile": profile,
        "input_medicines_json": json.dumps(inputs, ensure_ascii=False, separators=(",", ":")),
        "resolved_medicines_json": json.dumps(sorted({e["resolved_display_name"] for e in endpoints if e["identity_status"] == "RESOLVED"}), ensure_ascii=False, separators=(",", ":")),
        "summary_text": summary_text,
    }


def synthetic_reference() -> ReferenceData:
    aliases: dict[str, list[dict]] = defaultdict(list)
    entities = {}
    for i, name in enumerate(("A", "B", "C", "D", "E", "Advil", "Ibuprofen"), 1):
        cid = "SYN:DRUG:" + ("IBU" if name in ("Advil", "Ibuprofen") else name)
        entities.setdefault(cid, {"canonical_drug_id": cid, "ddinter_name": "Ibuprofen" if cid.endswith("IBU") else name})
        aliases[normalize_name(name)].append({"canonical_drug_id": cid,
            "ddinter_id": f"SYN{i}", "drugbank_id": f"SDB{i}",
            "ddinter_name": name, "drugbank_name": name, "mapping_id": f"SM{i}"})
    evidence = {}
    def add(a, b, sev="", db=False):
        pair = canonical_pair_key("SYN:DRUG:" + a, "SYN:DRUG:" + b)
        evidence[pair] = {"canonical_pair_id": phase5_pair_id(*pair), "canonical_drug_a": pair[0],
            "canonical_drug_b": pair[1], "ddinter_present": str(bool(sev)).lower(),
            "ddinter_severity": sev, "ddinter_severities_observed": sev,
            "drugbank_present": str(db).lower(), "unresolved_identity_flag": "false",
            "provenance": "SYNTHETIC_TEST_FIXTURE", "ddinter_evidence": "synthetic test record",
            "drugbank_interaction_evidence": "synthetic DrugBank fixture" if db else ""}
    add("A", "B", "Major"); add("A", "C", "Moderate"); add("B", "C", "Minor")
    add("D", "E", "Unknown"); add("A", "D", "", True)
    return ReferenceData(dict(aliases), {}, entities, evidence, {}, {}, {})


def run_test_cases(ref: ReferenceData) -> list[dict]:
    tests = []
    def record(test_id, description, expected, fn, note=""):
        try:
            actual = fn()
            passed = bool(actual)
            detail = str(actual)
        except Exception as exc:  # Validation report records the failing exception.
            passed, detail = False, f"{type(exc).__name__}: {exc}"
        tests.append({"test_id": test_id, "description": description, "expected": expected,
                      "status": "PASS" if passed else "FAIL", "details": detail, "fixture_note": note})
    syn = synthetic_reference()
    record("T01", "Two inputs produce one unordered pair", "total_pairs=1",
           lambda: len(generate_pairs(["A", "B"], syn)[1]) == 1)
    record("T02", "Three inputs produce three unordered pairs", "total_pairs=3",
           lambda: len(generate_pairs(["A", "B", "C"], syn)[1]) == 3)
    record("T03", "Four inputs produce six unordered pairs", "total_pairs=6",
           lambda: len(generate_pairs(["A", "B", "C", "D"], syn)[1]) == 6)
    record("T04", "Five inputs produce ten unordered pairs", "total_pairs=10",
           lambda: (lambda p: len(p) == 10 and len({r['pair_id'] for r in p}) == 10)(generate_pairs(["A", "B", "C", "D", "E"], syn)[1]))
    def duplicate_case():
        s, p, inp, dup = generate_pairs(["Advil", "Ibuprofen"], syn)
        return (s["total_pairs"] == 0 and s["duplicate_canonical_count"] == 1
                and inp[0]["canonical_drug_id"] == inp[1]["canonical_drug_id"]
                and dup[0]["issue"] == "DUPLICATE_CANONICAL_DRUG")
    record("T05", "Brand/generic aliases resolving to one canonical medicine are deduplicated", "DUPLICATE_CANONICAL_DRUG; no pair", duplicate_case,
           "Synthetic alias fixture only; production identities use frozen Phase 4.1 exact mappings.")
    def unknown_case():
        s, p, i, d = generate_pairs(["A", "Unlisted Mystery Medicine"], syn)
        return len(p) == 1 and p[0]["ddi_evidence_status"] == "IDENTITY_UNRESOLVED" and i[1]["identity_status"] == "UNRESOLVED"
    record("T06", "Unrecognized input remains unresolved in its generated pair", "IDENTITY_UNRESOLVED", unknown_case)
    record("T07", "Major DDInter severity is preserved", "OBSERVED_MAJOR",
           lambda: generate_pairs(["A", "B"], syn)[1][0]["ddi_evidence_status"] == "OBSERVED_MAJOR")
    record("T08", "Unknown DDInter severity is not treated as safe", "OBSERVED_UNKNOWN",
           lambda: generate_pairs(["D", "E"], syn)[1][0]["ddi_evidence_status"] == "OBSERVED_UNKNOWN"
           and generate_pairs(["D", "E"], syn)[1][0]["ddinter_severity"] == "Unknown")
    def db_only_case():
        s, p, _, _ = generate_pairs(["A", "D"], syn)
        return (p[0]["ddi_evidence_status"] == "DRUGBANK_SUPPORTED_ONLY" and not p[0]["ddinter_severity"]
                and s["observed_interaction_pairs"] == 0 and s["drugbank_only_pairs"] == 1
                and s["evidence_coverage"] == 1 and s["interaction_density"] == 0)
    record("T09", "DrugBank-only evidence receives no invented severity", "DRUGBANK_SUPPORTED_ONLY; blank severity", db_only_case)
    record("T10", "No matching evidence is labeled no recorded evidence, not safe", "NO_RECORDED_DDI_EVIDENCE",
           lambda: generate_pairs(["A", "E"], syn)[1][0]["ddi_evidence_status"] == "NO_RECORDED_DDI_EVIDENCE")
    record("T11", "Missing Phase 7 prediction has no imputed score", "MODEL_UNAVAILABLE; blank score",
           lambda: (lambda r: r["model_status"] == "MODEL_UNAVAILABLE" and r["model_score"] == "")(
               generate_pairs(["A", "B"], syn)[1][0]))
    def hub_case():
        s, _, _, _ = generate_pairs(["A", "B", "C", "D"], syn)
        return (s["maximum_interaction_degree"] == 3 and s["central_interaction_node_ids"] == "SYN:DRUG:A"
                and s["central_interaction_partner_count"] == 3)
    record("T12", "Unique highly connected medicine is reported structurally", "degree=3; central node A", hub_case)
    def insufficient_case():
        s, p, _, _ = generate_pairs(["A", "E"], syn)
        return (s["regimen_profile_status"] == "INSUFFICIENT_EVIDENCE" and s["no_recorded_evidence_pairs"] == 1
                and s["total_resolvable_pairs"] == 1 and s["evidence_coverage"] == 0)
    record("T13", "All evidence-absent regimen returns insufficient evidence profile", "INSUFFICIENT_EVIDENCE", insufficient_case)
    def mixed_case():
        s, p, _, _ = generate_pairs(["A", "B", "C", "D", "E"], syn)
        status = Counter(r["ddi_evidence_status"] for r in p)
        return (s["major_pairs"] == 1 and s["moderate_pairs"] == 1 and s["minor_pairs"] == 1
                and s["unknown_severity_pairs"] == 1 and s["drugbank_only_pairs"] == 1
                and s["no_recorded_evidence_pairs"] == 5 and status["NO_RECORDED_DDI_EVIDENCE"] == 5)
    record("T14", "Mixed five-drug profile keeps severity, DB-only and absent pairs separate", "1 Major, 1 Moderate, 1 Minor, 1 Unknown, 1 DB-only, 5 absent", mixed_case)
    # Production-side checks exercise frozen exact resolution and model fail-closed behavior.
    record("T15", "Frozen Phase 4.1 alias resolves exactly", "RESOLVED canonical identity",
           lambda: resolve_input("  ABACAVIR  ", ref)["identity_status"] == "RESOLVED")
    record("T16", "Production pair with no persisted usable model output is unavailable", "MODEL_UNAVAILABLE; blank score",
           lambda: (lambda r: r["model_status"] == "MODEL_UNAVAILABLE" and r["model_score"] == "")(
               generate_pairs(["Abacavir", "Acamprosate"], ref)[1][0]))
    record("T17", "Pair generation rejects a one-medicine input", "INVALID; zero pairs",
           lambda: (lambda s, p: s["validation_status"] == "INVALID" and not p)(*generate_pairs(["Abacavir"], ref)[:2]))
    record("T18", "Model score is retained as ranking evidence, not renamed as probability", "MODEL_AVAILABLE; score column and name retained",
           lambda: (lambda r: r["model_status"] == "MODEL_AVAILABLE" and r["model_name"] == MODEL_NAME
                    and bool(r["model_score"]) and r["model_score_semantics"] == "ranking score; not a clinical probability")(
               generate_pairs(["Nystatin", "Hydromorphone"], ref)[1][0]))
    record("T19", "An actual Phase 4.1 unresolved identity remains unresolved with its source IDs", "UNRESOLVED; source IDs retained",
           lambda: (lambda r: r["identity_status"] == "UNRESOLVED"
                    and "DDInter:DDInter100" in r["source_identity_ids"]
                    and "DrugBank:DB11003" in r["source_identity_ids"]
                    and bool(r["unresolved_reason"]))(resolve_input("Anthrax vaccine", ref)))
    record("T20", "More than five inputs are rejected", "INVALID; zero pairs",
           lambda: (lambda s, p: s["validation_status"] == "INVALID" and not p)(
               *generate_pairs(["A", "B", "C", "D", "E", "A"], syn)[:2]))
    return tests


def make_examples(ref: ReferenceData) -> list[tuple[str, list[str]]]:
    # Real, deterministic examples selected from the frozen evidence tables.
    return [
        ("EX_MAJOR", ["Tofacitinib", "Everolimus"]),
        ("EX_UNKNOWN_MODEL", ["Nystatin", "Hydromorphone"]),
        ("EX_DRUGBANK_ONLY", ["Ketorolac", "Etanercept"]),
        ("EX_NO_RECORD", ["Abacavir", "Acamprosate"]),
        ("EX_DUPLICATE_CANONICAL", ["Abacavir", "Abacavir"]),
        ("EX_UNRESOLVED_INPUT", ["Abacavir", "Unlisted Mystery Medicine"]),
        ("EX_MIXED_FIVE_DRUG", ["Tofacitinib", "Everolimus", "Nystatin", "Hydromorphone", "Abacavir"]),
    ]


def build_once(ref: ReferenceData, baseline_hashes: dict[str, str], deterministic_runs: int) -> dict[str, str]:
    OUT.mkdir(parents=True, exist_ok=True)
    all_pairs: list[dict] = []
    all_summaries: list[dict] = []
    example_summaries: list[dict] = []
    examples = make_examples(ref)
    for example_id, names in examples:
        summary, pairs, inputs, duplicates = generate_pairs(names, ref)
        summary["example_case"] = example_id
        all_summaries.append(summary)
        for row in pairs:
            row["example_case"] = example_id
            all_pairs.append(row)
        example_summaries.append({"example_case": example_id, **summary})

    tests = run_test_cases(ref)
    if any(r["status"] != "PASS" for r in tests):
        raise AssertionError("Phase 8 internal validation cases failed")
    write_csv(OUT / "pairwise_regimen_results.csv", all_pairs)
    write_csv(OUT / "regimen_summary.csv", all_summaries)
    write_csv(OUT / "regimen_examples.csv", example_summaries)
    write_csv(OUT / "test_cases.csv", tests)

    after = protected_hashes()
    changed = sorted(p for p, h in baseline_hashes.items() if after.get(p) != h)
    added = sorted(set(after) - set(baseline_hashes))
    removed = sorted(set(baseline_hashes) - set(after))
    integrity_rows = [{"path": p, "sha256_before": h, "sha256_after": after.get(p, "MISSING"),
                       "changed": str(after.get(p) != h).lower()} for p, h in sorted(baseline_hashes.items())]
    write_csv(OUT / "source_integrity.csv", integrity_rows)
    if changed or added or removed:
        raise RuntimeError(f"Protected input inventory/hash changed: changed={changed[:5]}, added={added[:5]}, removed={removed[:5]}")

    manifest_rows = []
    inputs = [IDENTITY, UNRESOLVED] + [INTEGRATED / f for f in PHASE5_FILES] + [MODEL / f for f in PHASE7_FILES]
    inputs += [DATA / "graph" / "prediction_dataset.csv", DATA / "graph" / "node_split.csv"]
    for path in sorted(set(inputs), key=lambda p: p.as_posix()):
        rel = path.relative_to(ROOT).as_posix()
        manifest_rows.append({"record_type": "INPUT", "name": rel, "sha256": sha256_file(path),
                              "value": "frozen Phase 4.1 / Phase 5 / Phase 6 / Phase 7 input"})
    for name, value in (("engine_version", "phase8-v1"), ("python_version", sys.version.split()[0]),
                        ("identity_matching", "Unicode NFC + trim + casefold + whitespace collapse; exact lookup only"),
                        ("model_selection", f"{MODEL_NAME}; PAIR_HOLDOUT; seed {MODEL_SEED}; persisted test prediction only"),
                        ("model_score_policy", "requires persisted prediction and BOTH_ENDPOINTS_SEEN; otherwise blank/MODEL_UNAVAILABLE"),
                        ("evidence_coverage_denominator", "resolvable pairs; excludes any pair with unresolved identity/evidence"),
                        ("interaction_density_denominator", "resolvable pairs; numerator is DDInter-supported pairs"),
                        ("central_node_rule", "unique maximum observed-edge degree >= 2; structural label only"),
                        ("regimen_classification", "profile only; INSUFFICIENT_EVIDENCE only when no supported evidence; no clinical thresholds"),
                        ("determinism_repetitions", str(deterministic_runs))):
        manifest_rows.append({"record_type": "CONFIG", "name": name, "sha256": "", "value": value})
    write_csv(OUT / "build_manifest.csv", manifest_rows)

    validation = make_validation_report(tests, all_pairs, all_summaries, integrity_rows, deterministic_runs)
    (OUT / "validation_report.md").write_text(validation, encoding="utf-8", newline="\n")
    report = make_engine_report(ref, all_pairs, all_summaries)
    (OUT / "regimen_engine_report.md").write_text(report, encoding="utf-8", newline="\n")
    return {name: sha256_file(OUT / name) for name in OUTPUT_FILES}


def make_validation_report(tests, pairs, summaries, integrity, repetitions) -> str:
    statuses = Counter(r["ddi_evidence_status"] for r in pairs)
    return "\n".join([
        "# Phase 8 Validation Report", "",
        f"Deterministic full-build repetitions completed: {repetitions}.",
        f"Internal test cases: {len(tests)}; passed: {sum(t['status']=='PASS' for t in tests)}; failed: {sum(t['status']!='PASS' for t in tests)}.",
        f"Frozen protected file rows: {len(integrity)}; changed: {sum(r['changed']=='true' for r in integrity)}.",
        f"Example pair rows: {len(pairs)} across {len(summaries)} example regimens.",
        "",
        "## Input and identity validation", "",
        "PASS: 2–5 raw medicine input limit is enforced; fewer than two effective unique entries returns validation errors. Exact Unicode/case/whitespace-normalized aliases use only the frozen Phase 4.1 crosswalk. No fuzzy or external matching is performed. Duplicate canonical medicines are reported and do not form pairs. Unresolved names remain as explicit unresolved endpoints and are not counted as evidence-free resolvable pairs.", "",
        "## Pair generation", "",
        "PASS: every unordered pair among effective endpoints is generated once. Tests verify 1, 3, 6 and 10 pairs for 2, 3, 4 and 5 medicines; pair ordering is deterministic.", "",
        "## Evidence semantics", "",
        f"Observed example statuses: `{json.dumps(dict(sorted(statuses.items())), sort_keys=True)}`.",
        "PASS: DDInter severity is preserved; Unknown remains OBSERVED_UNKNOWN; DrugBank-only records receive no invented severity; no-record status is not safe/negative; Phase 5 unresolved-identity evidence is excluded from confirmed evidence.", "",
        "## Model policy", "",
        f"PASS: model source is persisted Phase 7 {MODEL_NAME} pair-holdout seed {MODEL_SEED} test rows only. A score is emitted only when a matching stored prediction exists and Phase 6 marks BOTH_ENDPOINTS_SEEN. Other pairs retain evidence classification and receive MODEL_UNAVAILABLE with blank score. No Phase 7 retraining or clinical-probability interpretation occurs.", "",
        "## Aggregation and network", "",
        "PASS: evidence coverage denominator is resolvable pairs only; its numerator includes DDInter and DrugBank-supported pairs. `observed_interaction_pairs` and interaction-density numerator mean DDInter-supported pairs; the separate DrugBank-only count is not assigned a DDInter severity. Unresolved pairs are excluded, not treated as absent evidence. Network edges include both supported sources. No pair scores are summed and no arbitrary high/moderate/low clinical thresholds are used. The central-node rule identifies a unique maximum degree of at least two and is structural only.", "",
        "## Determinism and integrity", "",
        "Repeated builds compare hashes for all eight output artifacts. No timestamps enter deterministic artifacts. source_integrity.csv stores before/after SHA-256 values for all protected files under datasets/audit, integrated, graph, modeling and frozen source-data folders.", "",
        "See test_cases.csv for each test's assertion result and details.", "",
        "## Phase 8 decision", "", "READY FOR PHASE 9", "",
        "Phase 8 passed deterministic build, evidence-semantics, model fail-closed, provenance, validation and protected-input integrity checks. This readiness is for the next research phase only; it does not imply clinical validation."
    ])


def make_engine_report(ref: ReferenceData, pair_rows, summaries) -> str:
    return "\n".join([
        "# Phase 8 — Regimen-Level DDI Risk Aggregation Engine", "",
        "## Scope and safety", "",
        "Accepts 2–5 medicine names and provides an evidence-aware `REGIMEN_DDI_PROFILE`. This is not a patient harm probability, clinical risk score, or safety determination.", "",
        "## Frozen inputs", "",
        "Identity uses the Phase 4.1 frozen confirmed crosswalk plus its separate unresolved list. Evidence uses the Phase 5 canonical relationship table, evidence view, entities, DrugBank interactions, target/mechanism context references, and unresolved identity links. The model join uses Phase 7's persisted pair-holdout seed-2026 HistGradientBoosting test predictions and Phase 6 feature availability. No prior-phase file is modified.", "",
        "## Resolution and pair generation", "",
        "Names undergo Unicode NFC normalization, trimming, casefolding and whitespace collapse, then exact lookup only. Each input name and source identity IDs are retained. Ambiguous or explicitly unresolved names remain `IDENTITY_UNRESOLVED`. Duplicate canonical medicines are called `DUPLICATE_CANONICAL_DRUG`, are retained in the input details, and are excluded from effective pair generation. All unordered pairs of remaining resolved/unresolved inputs are emitted once.", "",
        "## Evidence classification", "",
        "Pair statuses include OBSERVED_MAJOR, OBSERVED_MODERATE, OBSERVED_MINOR, OBSERVED_UNKNOWN, DRUGBANK_SUPPORTED_ONLY, NO_RECORDED_DDI_EVIDENCE, and IDENTITY_UNRESOLVED. `NO_RECORDED_DDI_EVIDENCE` means only no matching record in this integrated evidence layer; it does not mean safe or non-interacting. Unknown severity is not treated as safe. DrugBank-only evidence has no assigned severity.", "",
        "## Model support", "",
        f"The selected candidate is the Phase 7 {MODEL_NAME} model (highest pair-holdout AP). The engine does not retrain it. A pair receives a ranking score only if the exact canonical pair has a persisted seed-{MODEL_SEED} pair-holdout test prediction and Phase 6 feature availability is BOTH_ENDPOINTS_SEEN. Otherwise its model status is MODEL_UNAVAILABLE and score is blank. The score is ranking evidence, not a probability of harm.", "",
        "## Regimen summary definitions", "",
        "`total_resolvable_pairs` excludes identity-unresolved evidence pairs. `evidence_coverage` = DDInter or DrugBank supported pairs / resolvable pairs. `interaction_density` = DDInter-supported pairs / resolvable pairs; `all_source_interaction_density` additionally includes DrugBank-only pairs. Unresolved pairs are counted separately.", "",
        "The observed interaction network includes DDInter and DrugBank-only supported pairs. Interacting-drug count, maximum degree, connected components, largest active component, and maximum-degree edge share describe graph structure only. A central node is reported only when a unique node has maximum degree at least two; it is not called dangerous.", "",
        "No high/moderate/low regimen risk thresholds were invented. A regimen with no supported evidence receives INSUFFICIENT_EVIDENCE; otherwise its classification is EVIDENCE_PROFILE_ONLY and the separate severity/evidence counts remain visible. Pair model scores are not summed.", "",
        "## Decision", "",
        "READY FOR PHASE 9. This indicates the evidence aggregation engine passed its stated research validation; it is not clinical validation or a patient safety determination.", "",
        "## Reproducibility", "",
        "Run `python pipeline/regimen/engine.py --verify-reruns 3` after installing no additional packages (stdlib only). The command compares all output SHA-256 hashes across three full builds and fails on any difference or protected-source mutation. For a direct programmatic regimen, call `ref = load_reference(); summary, pairs, inputs, duplicate_details = generate_pairs([\"Drug A\", \"Drug B\"], ref)`.", "",
        "## Example build", "",
        f"The checked-in example set contains {len(summaries)} deterministic regimens and {len(pair_rows)} pair rows. Per-case and per-pair results are in regimen_examples.csv and pairwise_regimen_results.csv.", ""
    ])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-reruns", type=int, default=3, help="Number of complete builds to run and compare (minimum 2).")
    args = parser.parse_args()
    if args.verify_reruns < 2:
        parser.error("--verify-reruns must be at least 2")
    OUT.mkdir(parents=True, exist_ok=True)
    before = protected_hashes()
    ref = load_reference()
    reference_hashes = before
    previous = None
    for run_number in range(1, args.verify_reruns + 1):
        hashes = build_once(ref, reference_hashes, args.verify_reruns)
        if previous is not None and hashes != previous:
            raise RuntimeError(f"Non-deterministic output detected on build repetition {run_number}")
        previous = hashes
        print(f"Phase 8 deterministic build {run_number}/{args.verify_reruns}: {len(hashes)} outputs hashed", flush=True)
    after = protected_hashes()
    if before != after:
        raise RuntimeError("Phase 1–7 protected inputs changed during Phase 8 build")
    print(f"Phase 8 completed: {len(run_test_cases(ref))} checks passed; protected files unchanged.", flush=True)


if __name__ == "__main__":
    main()
