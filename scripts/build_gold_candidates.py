"""Propose unverified gold-set candidates from repository evidence only."""
from __future__ import annotations

import csv
import itertools
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests/gold/gold_pairs.csv"
FIELDS = ["pair_id", "drug_a", "drug_b", "expected_verdict", "expected_severity", "expected_mechanism_enzyme",
          "reference_citation", "verified_by", "split", "notes", "status"]
TARGETS = [("DDInter_Major", 12), ("DDInter_Moderate", 6), ("DDInter_Minor", 3),
           ("DrugBank_only", 3), ("No_record", 4), ("Invalid_or_unresolved", 4),
           ("Rule_silent_control", 4)]


def read(path):
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def main():
    """Create 36 repository-derived candidates without filling expert labels."""
    sys.path.insert(0, str(ROOT))
    from pipeline.mechanism.current_rules import evaluate_pair
    from app.mechanism import MechanismStore

    relations = read(ROOT / "datasets/integrated/canonical_ddi_relationships.csv")
    entities = read(ROOT / "datasets/integrated/drug_entities.csv")
    names = {r["canonical_drug_id"]: r.get("ddinter_name", "") or r.get("drugbank_name", "") for r in entities}
    roles = set()
    for filename in ("drug_enzyme_role.csv", "drug_transporter_role.csv", "drug_target_action.csv"):
        roles.update(r["drug_id"] for r in read(ROOT / "datasets/mechanism" / filename) if r.get("drug_id"))
    candidates = []
    mechanisms = MechanismStore()

    def add(group, rows, limit, detail, prefer_rule=False):
        selected = []
        if prefer_rule:
            ranked = []
            for a, b in rows:
                if a == b or not names.get(a) or not names.get(b) or frozenset((a, b)) in seen:
                    continue
                fires = bool(evaluate_pair(a, b, mechanisms))
                ranked.append((not fires, a, b, fires))
            ranked.sort()
            ordered = ((a, b, fires) for _rank, a, b, fires in ranked)
        else:
            ordered = ((a, b, False) for a, b in rows)
        for a, b, rule_fires in ordered:
            if a == b or not names.get(a) or not names.get(b):
                continue
            key = frozenset((a, b))
            if key in seen:
                continue
            if group == "Rule_silent_control" and evaluate_pair(a, b, mechanisms):
                continue
            seen.add(key)
            note = f"candidate_unverified; {group}; {detail}"
            if group.startswith("DDInter_") and rule_fires:
                note += "; source-table mechanism rule also fires (candidate only)"
            selected.append({"drug_a": names[a], "drug_b": names[b], "notes": note})
            if len(selected) >= limit:
                break
        candidates.extend(selected)
        print(f"{group}: proposed {len(selected)} / {limit}")
        if len(selected) != limit:
            raise SystemExit(f"Repository evidence supplies {len(selected)} candidates for {group}, expected {limit}; no rows were fabricated.")

    seen = set()
    severity_map = {"Major": 12, "Moderate": 6, "Minor": 3}
    for severity, limit in severity_map.items():
        rows = [(r["canonical_drug_a"], r["canonical_drug_b"]) for r in relations
                if r.get("ddinter_severity") == severity and r["canonical_drug_a"] in roles and r["canonical_drug_b"] in roles]
        add(f"DDInter_{severity}", rows, limit, "selected from source-recorded severity with M3 coverage at both endpoints", prefer_rule=True)
    db_rows = [(r["canonical_drug_a"], r["canonical_drug_b"]) for r in relations
               if r.get("ddinter_present") == "false" and r.get("drugbank_present") == "true"]
    add("DrugBank_only", db_rows, 3, "selected from Phase 5 source rows with DDInter absent and DrugBank present")

    evidenced = {frozenset((r["canonical_drug_a"], r["canonical_drug_b"])) for r in relations}
    eligible = sorted(cid for cid in names if cid in roles and names.get(cid))
    no_record = ((a, b) for a, b in itertools.combinations(eligible, 2) if frozenset((a, b)) not in evidenced)
    add("No_record", no_record, 4, "query over pairs absent from Phase 5 evidence rows; candidate only")

    unresolved = read(ROOT / "datasets/audit/final_identity_unresolved.csv")
    resolved_names = sorted({names[cid] for cid in names if cid in roles and names[cid]})
    invalid_candidates = []
    for idx, row in enumerate(unresolved[:4], 1):
        if not row.get("ddinter_name"):
            continue
        candidates.append({"drug_a": resolved_names[idx - 1], "drug_b": row.get("ddinter_name", ""),
                           "notes": "candidate_unverified; unresolved Phase 4.1 identity from repository audit"})
        invalid_candidates.append(1)
    if len(invalid_candidates) != 4:
        raise SystemExit("Repository audit does not contain four unresolved identities with names; candidates were not fabricated.")
    print(f"Invalid_or_unresolved: proposed {len(invalid_candidates)} / 4")

    # Controls are absent from recorded pairs and no source-traceable rule fires.
    silent = ((a, b) for a, b in itertools.combinations(eligible, 2) if frozenset((a, b)) not in evidenced)
    add("Rule_silent_control", silent, 4,
        "both medicines have source-role rows; no mechanism rule fires and no Phase 5 pair row is present")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for idx, candidate in enumerate(candidates, 1):
        rows.append({"pair_id": f"GOLD-CAND-{idx:03}", "drug_a": candidate["drug_a"], "drug_b": candidate["drug_b"],
                     "expected_verdict": "", "expected_severity": "", "expected_mechanism_enzyme": "",
                     "reference_citation": "", "verified_by": "", "split": "dev" if idx <= 18 else "test",
                     "notes": candidate["notes"], "status": "candidate_unverified"})
    with OUT.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader(); writer.writerows(rows)
    print(f"Wrote {len(rows)} unverified candidate rows to {OUT.relative_to(ROOT)}; expected labels/citations remain blank.")
    if len(rows) != sum(limit for _, limit in TARGETS):
        raise SystemExit("Candidate source coverage did not meet the 36-row design; no rows were fabricated.")


if __name__ == "__main__":
    main()
