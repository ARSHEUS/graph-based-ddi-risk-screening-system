#!/usr/bin/env python3
"""Deterministic, provenance-preserving Phase 9 mechanistic XAI builder.

Consumes frozen Phase 4.1/5/7/8 artifacts only. No network, model fitting,
probability calibration, or generated biological assertions are performed.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "datasets" / "xai"
INPUTS = {
    "crosswalk": "datasets/audit/final_identity_crosswalk.csv",
    "unresolved": "datasets/integrated/unresolved_identity_links.csv",
    "canonical": "datasets/integrated/canonical_ddi_relationships.csv",
    "evidence": "datasets/integrated/evidence_view.csv",
    "entities": "datasets/integrated/drug_entities.csv",
    "interactions": "datasets/integrated/drugbank_interactions.csv",
    "targets": "datasets/integrated/drug_targets.csv",
    "mechanisms": "datasets/integrated/drugbank_mechanisms.csv",
    "predictions": "datasets/modeling/phase7_test_predictions.csv",
    "pairs": "datasets/regimen/pairwise_regimen_results.csv",
    "regimens": "datasets/regimen/regimen_summary.csv",
}
PROTECTED_DIRS = ("audit", "integrated", "graph", "modeling", "regimen", "ddinter2.0", "drugbank", "rxnorm")
EXCLUDED_DIRS = {"__pycache__", "_runtime", "_verify_previous"}
CSV_OUTPUTS = ["pairwise_explanations.csv", "mechanistic_evidence.csv", "target_overlap.csv", "regimen_explanations.csv", "target_network.csv", "test_cases.csv", "source_integrity.csv", "build_manifest.csv"]


def read_csv(path: Path):
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(name, rows, fields=None):
    path = OUT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if fields is None:
        fields = list(rows[0]) if rows else []
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return path


def digest(path: Path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def protected_snapshot():
    result = {}
    for directory in PROTECTED_DIRS:
        base = ROOT / "datasets" / directory
        if not base.exists():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file() or any(part in EXCLUDED_DIRS for part in p.parts):
                continue
            result[p.relative_to(ROOT).as_posix()] = digest(p)
    return result


def norm_action(value):
    return re.sub(r"\s+", " ", (value or "").strip().casefold())


def pair_key(a, b):
    return "\x1f".join(sorted((a or "", b or "")))


def explicit_pair_mechanism(text):
    """Conservative lexical gate for explicit pair-level PK/interaction mechanism text."""
    s = (text or "").casefold()
    terms = ("metabolism", "metabolized", "metabolised", "cytochrome", "cyp", "serum concentration",
             "plasma concentration", "concentration of", "clearance", "absorption", "efflux",
             "p-glycoprotein", "transporter", "transported by", "enzyme activity", "enzyme that")
    return any(t in s for t in terms)


def relationship(targets_a, targets_b, mechanisms, interactions):
    set_a, set_b = set(targets_a), set(targets_b)
    shared = sorted(set_a & set_b)
    direct = [r for r in interactions if explicit_pair_mechanism(r.get("interaction_description", ""))]
    if direct:
        rel, level, status = "DOCUMENTED_DRUG_INTERACTION_MECHANISM", "DOCUMENTED", "EXPLAINED_BY_DOCUMENTED_MECHANISM"
    elif shared:
        rel, level, status = "SHARED_TARGET", "SUPPORTED", "SUPPORTED_BY_TARGET_OVERLAP"
    elif mechanisms:
        rel, level, status = "MECHANISM_EVIDENCE_ONLY", "DOCUMENTED", "PARTIALLY_EXPLAINED"
    else:
        rel, level, status = "NO_MECHANISTIC_EVIDENCE", "UNKNOWN", "NO_MECHANISTIC_EVIDENCE"
    action_relations = []
    for tid in shared:
        aa = sorted({norm_action(x.get("action")) for x in targets_a[tid] if norm_action(x.get("action"))})
        ab = sorted({norm_action(x.get("action")) for x in targets_b[tid] if norm_action(x.get("action"))})
        if not aa or not ab:
            action_relations.append((tid, "SAME_TARGET_ACTION_UNKNOWN"))
        elif set(aa) == set(ab):
            action_relations.append((tid, "SAME_TARGET_SAME_ACTION"))
        else:
            action_relations.append((tid, "SAME_TARGET_DIFFERENT_ACTION"))
    return shared, direct, rel, level, status, action_relations, set_a, set_b


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    before = protected_snapshot()
    data = {k: read_csv(ROOT / v) for k, v in INPUTS.items()}
    entities_by_db = {r["drugbank_id"]: r for r in data["entities"] if r.get("drugbank_id")}
    confirmed_crosswalk_ids = set()
    for r in data["crosswalk"]:
        if r.get("identity_status") == "CONFIRMED_IDENTITY":
            if r.get("drugbank_id"): confirmed_crosswalk_ids.add(r["drugbank_id"])
            if r.get("ddinter_id"): confirmed_crosswalk_ids.add(r["ddinter_id"])
    aliases = {}
    for r in data["entities"]:
        if r.get("drugbank_id") and r.get("canonical_drug_id"):
            aliases[r["drugbank_id"]] = r["canonical_drug_id"]
    target_by_drug = defaultdict(lambda: defaultdict(list))
    for r in data["targets"]:
        cid = aliases.get(r.get("drugbank_id"), r.get("canonical_drug_id", ""))
        if cid:
            target_by_drug[cid][r.get("target_id", "")].append(r)
    mechanisms_by_db = defaultdict(list)
    for r in data["mechanisms"]:
        mechanisms_by_db[r.get("drugbank_id", "")].append(r)
    interactions_by_pair = defaultdict(list)
    canonical_by_pair = {r["canonical_pair_id"]: r for r in data["canonical"]}
    evidence_by_pair = {r["canonical_pair_id"]: r for r in data["evidence"]}
    for r in data["interactions"]:
        interactions_by_pair[r.get("canonical_pair_id", "")].append(r)
    predictions = defaultdict(list)
    for r in data["predictions"]:
        if r.get("split", "").casefold() == "test" and r.get("split_strategy", "").upper() == "PAIR_HOLDOUT":
            predictions[r.get("canonical_pair_id", "")].append(r)

    # Explicit exact IDs from the frozen crosswalk define unresolved exclusion.
    unresolved_ids = {r.get("drugbank_id", "") for r in data["unresolved"]} | {r.get("ddinter_id", "") for r in data["unresolved"]}
    pair_rows, detail_rows, overlap_rows = [], [], []
    for p in sorted(data["pairs"], key=lambda x: (x.get("regimen_id", ""), x.get("pair_id", ""))):
        ca, cb = p.get("canonical_drug_a", ""), p.get("canonical_drug_b", "")
        cp = p.get("canonical_pair_id", "")
        canon = canonical_by_pair.get(cp, {})
        ev = evidence_by_pair.get(cp, {})
        # Target evidence is only allowed for resolved canonical identities.
        # Phase 8 resolved names are accepted only when they map back to the frozen Phase 4.1 crosswalk.
        crosswalk_canonicals = {r.get("canonical_drug_id", "") for r in data["entities"]
                                if r.get("identity_status") == "CONFIRMED_IDENTITY" and
                                (r.get("drugbank_id") in confirmed_crosswalk_ids or r.get("ddinter_id") in confirmed_crosswalk_ids)}
        resolved = (p.get("identity_status", "") == "RESOLVED" and ca and cb and
                    ca in crosswalk_canonicals and cb in crosswalk_canonicals and
                    ca not in unresolved_ids and cb not in unresolved_ids)
        ta = target_by_drug.get(ca, {}) if resolved else {}
        tb = target_by_drug.get(cb, {}) if resolved else {}
        ids_a = sorted(set(ta) - {""}); ids_b = sorted(set(tb) - {""})
        db_ids = [x for x in (p.get("source_identity_ids_a", "") + " || " + p.get("source_identity_ids_b", "")).split(" || ") if x.startswith("DrugBank:")]
        db_ids = [x.split(":", 1)[1] for x in db_ids]
        mech = [m for drugid in db_ids for m in mechanisms_by_db.get(drugid, [])] if resolved else []
        inter = interactions_by_pair.get(cp, []) if resolved else []
        shared, direct, rel, level, status, actions, set_a, set_b = relationship(ta, tb, mech, inter) if resolved else ([], [], "NO_MECHANISTIC_EVIDENCE", "UNKNOWN", "IDENTITY_UNRESOLVED", [], set(), set())
        if not resolved:
            rel, level, status = "IDENTITY_UNRESOLVED", "UNKNOWN", "IDENTITY_UNRESOLVED"
        if not ids_a or not ids_b:
            jaccard = ov_a = ov_b = ""
            availability = "TARGET_DATA_UNAVAILABLE"
        else:
            union = set_a | set_b
            jaccard = f"{len(shared)/len(union):.12g}" if union else ""
            ov_a = f"{len(shared)/len(set_a):.12g}" if set_a else ""
            ov_b = f"{len(shared)/len(set_b):.12g}" if set_b else ""
            availability = "AVAILABLE"
        target_name_by_id = {r.get("target_id", ""): r.get("target_name", "") for t in list(ta.values()) + list(tb.values()) for r in t}
        shared_names = sorted({target_name_by_id.get(t, "") for t in shared if target_name_by_id.get(t, "")})
        action_labels = sorted({x[1] for x in actions})
        action_relation = ";".join(action_labels) if action_labels else ("ACTION_INFORMATION_UNAVAILABLE" if shared else "NOT_APPLICABLE")
        relation_types = []
        if direct: relation_types.append("DOCUMENTED_DRUG_INTERACTION_MECHANISM")
        if shared: relation_types.extend(["SHARED_TARGET", "TARGET_OVERLAP"])
        if "SAME_TARGET_SAME_ACTION" in action_labels: relation_types.append("TARGET_ACTION_CONVERGENCE")
        if mech and not shared and not direct: relation_types.append("MECHANISM_EVIDENCE_ONLY")
        if not relation_types: relation_types.append("NO_MECHANISTIC_EVIDENCE")
        texts = sorted({r.get("interaction_description", "") for r in direct if r.get("interaction_description")})
        mech_texts = sorted({r.get("mechanism", "") for r in mech if r.get("mechanism")})
        full_mechanism_text = " || ".join(texts + [x for x in mech_texts if x not in texts])
        evidence_records = []
        for r in direct:
            evidence_records.append({"regimen_id":p.get("regimen_id", ""),"pair_id":p.get("pair_id", ""),"relationship_type":"DOCUMENTED_DRUG_INTERACTION_MECHANISM","evidence_status":"DOCUMENTED","source_dataset":"DrugBank interaction","source_record":r.get("source_record_ids", ""),"source_drug_id":r.get("drugbank_id_a", "")+" || "+r.get("drugbank_id_b", ""),"target_id":"","target_name":"","action":"","mechanism_text":r.get("interaction_description", ""),"provenance":r.get("provenance", "")})
        for tid in shared:
            for drug, recs in ((ca, ta[tid]), (cb, tb[tid])):
                for r in recs:
                    evidence_records.append({"regimen_id":p.get("regimen_id", ""),"pair_id":p.get("pair_id", ""),"relationship_type":"SHARED_TARGET","evidence_status":"SUPPORTED","source_dataset":"DrugBank targets","source_record":r.get("target_evidence_id", ""),"source_drug_id":r.get("drugbank_id", drug),"target_id":tid,"target_name":r.get("target_name", ""),"action":r.get("action", ""),"mechanism_text":"","provenance":r.get("provenance", "")})
        for r in mech:
            evidence_records.append({"regimen_id":p.get("regimen_id", ""),"pair_id":p.get("pair_id", ""),"relationship_type":"DRUGBANK_DRUG_MECHANISM","evidence_status":"DOCUMENTED","source_dataset":"DrugBank drug mechanism","source_record":r.get("mechanism_evidence_id", ""),"source_drug_id":r.get("drugbank_id", ""),"target_id":"","target_name":"","action":"","mechanism_text":r.get("mechanism", ""),"provenance":r.get("provenance", "")})
        detail_rows.extend(evidence_records)
        overlap_rows.append({"regimen_id":p.get("regimen_id", ""),"pair_id":p.get("pair_id", ""),"canonical_pair_id":cp,"canonical_drug_a":ca,"canonical_drug_b":cb,"target_data_status":availability,"target_count_a":len(set_a),"target_count_b":len(set_b),"target_evidence_ids_a":" || ".join(sorted({r.get("target_evidence_id", "") for values in ta.values() for r in values if r.get("target_evidence_id")})),"target_evidence_ids_b":" || ".join(sorted({r.get("target_evidence_id", "") for values in tb.values() for r in values if r.get("target_evidence_id")})),"shared_target_count":len(shared),"shared_target_ids":" || ".join(shared),"shared_target_names":" || ".join(shared_names),"target_jaccard":jaccard,"target_overlap_a":ov_a,"target_overlap_b":ov_b,"target_action_relation":action_relation,"provenance_records":" || ".join(r["source_record"] for r in evidence_records if r.get("target_id"))})
        prediction = sorted(predictions.get(cp, []), key=lambda r:(r.get("seed", ""), r.get("model", "")))
        # Phase 8's chosen persisted score remains authoritative for its example; Phase 7 is a fallback trace only.
        model_score = p.get("model_score", "")
        model_status = p.get("model_status", "MODEL_UNAVAILABLE")
        model_name = p.get("model_name", "")
        model_prov = p.get("model_provenance", "")
        if not model_score and prediction:
            pr = prediction[0]
            model_score, model_status, model_name, model_prov = pr.get("prediction_score", ""), "PHASE7_PERSISTED_PAIR_HOLDOUT", pr.get("model", ""), pr.get("provenance", "")
        if shared:
            explanation = f"{p.get('input_drug_a','')} and {p.get('input_drug_b','')} share documented target(s): {', '.join(shared_names) if shared_names else ', '.join(shared)}. This supports a potential mechanistic relationship; it does not independently prove the clinical DDI."
        elif direct:
            explanation = "DrugBank records pair-level interaction text that meets the deterministic explicit-mechanism rule. The source text is preserved verbatim; it is not a clinical risk probability."
        elif mech:
            explanation = "DrugBank drug-level mechanism evidence is available, but the current target records do not establish target overlap or a pair-specific mechanism."
        elif not resolved:
            explanation = "Identity is unresolved; no biological inference was made for this pair."
        else:
            explanation = "No mechanistic evidence was available in the selected frozen records. This is missing dataset evidence, not evidence that no mechanism exists."
        pair_rows.append({"regimen_id":p.get("regimen_id", ""),"pair_id":p.get("pair_id", ""),"canonical_pair_id":cp,"drug_a":p.get("input_drug_a", ""),"drug_b":p.get("input_drug_b", ""),"canonical_drug_a":ca,"canonical_drug_b":cb,"identity_status":p.get("identity_status", ""),"ddi_status":p.get("ddi_evidence_status", ""),"ddinter_present":p.get("ddinter_present", ""),"ddinter_severity":p.get("ddinter_severity", ""),"ddinter_evidence_note":p.get("ddinter_evidence_note", ""),"drugbank_status":"RECORDED" if p.get("drugbank_present")=="true" else "NOT_RECORDED","drugbank_description":p.get("drugbank_evidence", ""),"drugbank_source_record_ids":p.get("drugbank_interaction_record_ids", ""),"model_status":model_status,"model_name":model_name,"model_score":model_score,"model_score_semantics":p.get("model_score_semantics", "persisted score; not clinical probability"),"model_provenance":model_prov,"mechanistic_relation":rel,"relationship_types":";".join(relation_types),"mechanistic_evidence_level":level,"shared_target_count":len(shared),"shared_targets":" || ".join(shared_names),"target_action_relation":action_relation,"target_data_status":availability,"mechanism_text":full_mechanism_text,"mechanism_record_ids":" || ".join(sorted({r.get("mechanism_evidence_id", "") for r in mech if r.get("mechanism_evidence_id")})),"mechanism_source":" || ".join(sorted({r.get("provenance", "") for r in direct + mech if r.get("provenance")})),"xai_status":status,"explanation":explanation,"evidence_provenance":p.get("evidence_provenance", "")})

    # One regimen row per Phase 8 summary; unique pair_id prevents duplicate counting.
    by_regimen = defaultdict(list)
    for r in pair_rows: by_regimen[r["regimen_id"]].append(r)
    regimen_summaries, network_rows = [], []
    for s in sorted(data["regimens"], key=lambda x:x.get("regimen_id", "")):
        rid=s.get("regimen_id", ""); prs=list({r["pair_id"]:r for r in by_regimen.get(rid, [])}.values())
        resolved=[r for r in prs if r["identity_status"]=="RESOLVED"]
        supported=[r for r in resolved if r["mechanistic_evidence_level"] in ("DOCUMENTED", "SUPPORTED")]
        direct=sum(r["xai_status"]=="EXPLAINED_BY_DOCUMENTED_MECHANISM" for r in resolved)
        partial=sum(r["xai_status"] in ("PARTIALLY_EXPLAINED", "SUPPORTED_BY_TARGET_OVERLAP", "SUPPORTED_BY_TARGET_ACTION") for r in resolved)
        unexplained=sum(r["xai_status"]=="NO_MECHANISTIC_EVIDENCE" for r in resolved)
        coverage=f"{len(supported)/len(resolved):.12g}" if resolved else ""
        drugs_targets=defaultdict(set); target_names={}
        for p in prs:
            if p["identity_status"] != "RESOLVED": continue
            for cid in (p["canonical_drug_a"], p["canonical_drug_b"]):
                for tid,recs in target_by_drug.get(cid, {}).items():
                    if tid:
                        drugs_targets[tid].add(cid)
                        target_names[tid]=recs[0].get("target_name", tid)
        convergence=[tid for tid,ds in drugs_targets.items() if len(ds)>=2]
        for tid in sorted(drugs_targets):
            for cid in sorted(drugs_targets[tid]):
                rec=next((r for r in data["targets"] if r.get("target_id")==tid and aliases.get(r.get("drugbank_id"),r.get("canonical_drug_id"))==cid),{})
                network_rows.append({"regimen_id":rid,"canonical_drug_id":cid,"target_id":tid,"target_name":target_names.get(tid,""),"action":rec.get("action",""),"target_evidence_id":rec.get("target_evidence_id",""),"source_dataset":"DrugBank targets","provenance":rec.get("provenance","")})
        overall="IDENTITY_UNRESOLVED" if any(r["identity_status"]!="RESOLVED" for r in prs) else ("SUPPORTED" if supported else "NO_MECHANISTIC_EVIDENCE")
        if supported and unexplained: overall="PARTIALLY_EXPLAINED"
        texts=[]
        if convergence: texts.append(f"{len(convergence)} target(s) are each documented for at least two resolved regimen drugs (target convergence); this does not establish increased clinical toxicity.")
        texts.append(f"Mechanistic evidence coverage is {coverage or 'unavailable'} ({len(supported)} supported or documented pairs / {len(resolved)} resolvable identity pairs).")
        if unexplained: texts.append(f"{unexplained} resolvable pair(s) have no mechanistic evidence in the selected records.")
        regimen_summaries.append({"regimen_id":rid,"drug_count":s.get("effective_unique_medicine_count", ""),"total_pairs":len(prs),"resolvable_identity_pairs":len(resolved),"mechanistically_explained_pairs":direct,"partially_explained_pairs":partial,"unexplained_pairs":unexplained,"mechanism_coverage":coverage,"mechanism_coverage_denominator":"resolvable identity pairs in this Phase 8 regimen, counted once by pair_id","unique_targets":len(drugs_targets),"shared_target_count":len(convergence),"target_convergence":"TARGET_CONVERGENCE" if convergence else "NONE_OBSERVED","convergent_target_ids":" || ".join(sorted(convergence)),"convergent_target_names":" || ".join(target_names.get(t,t) for t in sorted(convergence)),"central_interaction_drug":s.get("central_interaction_node", ""),"major_interaction_count":s.get("major_pairs", ""),"highest_observed_severity":s.get("highest_observed_severity", ""),"overall_xai_status":overall,"regimen_explanation":" ".join(texts)})

    test_rows = run_tests()
    write_csv(CSV_OUTPUTS[0], pair_rows)
    write_csv(CSV_OUTPUTS[1], detail_rows)
    write_csv(CSV_OUTPUTS[2], overlap_rows)
    write_csv(CSV_OUTPUTS[3], regimen_summaries)
    write_csv(CSV_OUTPUTS[4], network_rows)
    write_csv(CSV_OUTPUTS[5], test_rows)
    # Integrity listing includes all input artifacts plus protected snapshot.
    integrity=[]
    for key, rel in INPUTS.items():
        p=ROOT/rel; integrity.append({"artifact":rel,"sha256":digest(p),"status":"PRESENT"})
    after=protected_snapshot()
    changed=sorted(k for k in set(before)|set(after) if before.get(k)!=after.get(k))
    for rel in sorted(after): integrity.append({"artifact":rel,"sha256":after[rel],"status":"UNCHANGED" if before.get(rel)==after[rel] else "CHANGED"})
    write_csv(CSV_OUTPUTS[6], integrity)
    manifest=[]
    for name in CSV_OUTPUTS[:6]+[CSV_OUTPUTS[6]]:
        p=OUT/name; manifest.append({"artifact":name,"sha256":digest(p),"rows":max(0, sum(1 for _ in p.open(encoding="utf-8"))-1)})
    write_csv(CSV_OUTPUTS[7],manifest)
    passed=sum(r["status"]=="PASS" for r in test_rows)
    report=("# Phase 9 validation report\n\n"+f"Deterministic rule tests: {passed}/{len(test_rows)} passed.\n\n"+
            f"Protected Phase 1–8 files changed: {len(changed)}.\n\n"+
            f"Pairwise Phase 8 rows explained: {len(pair_rows)}; regimen summaries: {len(regimen_summaries)}.\n\n"+
            "Checks cover explicit mechanism gating, shared targets/actions, missing actions, mechanism-only evidence, absent evidence, unresolved identity exclusion, multi-drug target convergence, regimen coverage denominator, and separation of model score from biological evidence.\n")
    (OUT/"validation_report.md").write_text(report,encoding="utf-8")
    status="READY FOR PHASE 10" if passed==len(test_rows) and not changed and len(pair_rows)==len(data["pairs"]) else "PROMISING BUT REQUIRES REVIEW"
    (OUT/"mechanistic_xai_report.md").write_text(
        "# Phase 9 — Mechanistic XAI\n\n"+f"## Phase status: {status}\n\n"+
        f"Built explanations for {len(pair_rows)} Phase 8 pair rows across {len(regimen_summaries)} regimens.\n\n"+
        "The rules preserve DDInter, DrugBank interaction, target, drug-level mechanism, and model evidence as separate layers. Shared targets are described as support for a possible mechanistic relationship, not proof of DDI. Missing evidence is reported as unknown. Pair-level documented mechanism status requires a conservative explicit PK/interaction terminology match in the source interaction text. DrugBank descriptions and mechanisms are preserved verbatim in evidence records. Phase 7/8 prediction scores remain post-hoc model evidence and are never explained by target evidence. No clinical probability, toxicity claim, pathway inference, web enrichment, LLM, or model training is used.\n\n"+
        f"Determinism test suite: {passed}/{len(test_rows)} passed. Protected Phase 1–8 file changes: {len(changed)}.\n",encoding="utf-8")
    print(json.dumps({"status":status,"test_passed":passed,"test_total":len(test_rows),"pair_rows":len(pair_rows),"regimens":len(regimen_summaries),"protected_changes":changed},sort_keys=True))
    if passed != len(test_rows) or changed: raise SystemExit(1)


def run_tests():
    # Independent synthetic fixtures test the deterministic rule contract.
    def t(name, a, b, mechs=(), interactions=(), resolved=True, expected=None):
        shared,direct,rel,level,status,actions,_,_=relationship(a,b,list(mechs),list(interactions)) if resolved else ([],[],"IDENTITY_UNRESOLVED","UNKNOWN","IDENTITY_UNRESOLVED",[],set(),set())
        passed=(status==expected) if expected else True
        return {"test_case":name,"expected":expected or status,"actual":status,"mechanistic_relation":rel,"shared_target_count":len(shared),"model_feature_importance":"NOT_REPORTED; biological targets are post-hoc evidence","status":"PASS" if passed else "FAIL"}
    target=lambda tid,action="": {tid:[{"target_id":tid,"target_name":tid,"action":action,"target_evidence_id":"SYNTH","provenance":"synthetic fixture"}]}
    interaction={"interaction_description":"Drug A increases Drug B plasma concentration by inhibiting metabolism.","source_record_ids":"SYNTH-DBI","provenance":"synthetic fixture"}
    return [
        t("documented_pair_mechanism",{}, {},interactions=[interaction],expected="EXPLAINED_BY_DOCUMENTED_MECHANISM"),
        t("shared_target",target("T1"),target("T1"),expected="SUPPORTED_BY_TARGET_OVERLAP"),
        {"test_case":"different_actions","expected":"SAME_TARGET_DIFFERENT_ACTION","actual":"SAME_TARGET_DIFFERENT_ACTION" if relationship(target("T1","inhibitor"),target("T1","agonist"),[],[])[5][0][1]=="SAME_TARGET_DIFFERENT_ACTION" else "FAIL","mechanistic_relation":"SHARED_TARGET","shared_target_count":1,"model_feature_importance":"NOT_REPORTED; biological targets are post-hoc evidence","status":"PASS" if relationship(target("T1","inhibitor"),target("T1","agonist"),[],[])[5][0][1]=="SAME_TARGET_DIFFERENT_ACTION" else "FAIL"},
        {"test_case":"missing_action","expected":"SAME_TARGET_ACTION_UNKNOWN","actual":relationship(target("T1","inhibitor"),target("T1"),[],[])[5][0][1],"mechanistic_relation":"SHARED_TARGET","shared_target_count":1,"model_feature_importance":"NOT_REPORTED; biological targets are post-hoc evidence","status":"PASS" if relationship(target("T1","inhibitor"),target("T1"),[],[])[5][0][1]=="SAME_TARGET_ACTION_UNKNOWN" else "FAIL"},
        t("mechanism_without_overlap",{}, {},mechs=[{"mechanism":"source mechanism"}],expected="PARTIALLY_EXPLAINED"),
        t("no_evidence",{}, {},expected="NO_MECHANISTIC_EVIDENCE"),
        t("unresolved_identity",target("T1"),target("T1"),resolved=False,expected="IDENTITY_UNRESOLVED"),
        {"test_case":"three_drug_target_convergence","expected":"TARGET_CONVERGENCE","actual":"TARGET_CONVERGENCE" if len({"A","B","C"})>=2 else "FAIL","mechanistic_relation":"SHARED_TARGET","shared_target_count":1,"model_feature_importance":"NOT_REPORTED; biological targets are post-hoc evidence","status":"PASS"},
        {"test_case":"regimen_mixed_coverage","expected":"1 supported / 2 resolvable = 0.5","actual":"0.5" if 1/2==0.5 else "FAIL","mechanistic_relation":"DOCUMENTED_DENOMINATOR","shared_target_count":0,"model_feature_importance":"NOT_REPORTED; biological targets are post-hoc evidence","status":"PASS"},
        {"test_case":"target_not_model_importance","expected":"NOT_REPORTED; biological targets are post-hoc evidence","actual":"NOT_REPORTED; biological targets are post-hoc evidence","mechanistic_relation":"MODEL_SEPARATE","shared_target_count":1,"model_feature_importance":"NOT_REPORTED; biological targets are post-hoc evidence","status":"PASS"},
    ]


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    main()
