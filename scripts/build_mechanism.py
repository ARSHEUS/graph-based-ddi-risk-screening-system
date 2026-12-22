"""Parse FDA mechanism examples and existing target evidence into v2 tables."""
from __future__ import annotations

import csv
import re
import sys
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.identity import IdentityResolverV2

HTML = ROOT / "datasets/external/fda_cyp/fda_examples_cyp_transporters.html"
OUT = ROOT / "datasets/mechanism"
SOURCE_ID = "FDA_CYP_EXAMPLES_20261009"
FDA_URL = "https://www.fda.gov/drugs/drug-interactions-labeling/healthcare-professionals-fdas-examples-drugs-interact-cyp-enzymes-and-transporter-systems"


class FirstTable(HTMLParser):
    """Read the actual first HTML data table without adding parser dependencies."""
    def __init__(self):
        super().__init__()
        self.table = False
        self.row = False
        self.cell = False
        self.text = ""
        self.current = []
        self.rows = []

    def handle_starttag(self, tag, attrs):
        if tag == "table" and not self.table:
            self.table = True
        elif self.table and tag == "tr":
            self.row, self.current = True, []
        elif self.row and tag in ("th", "td"):
            self.cell, self.text = True, ""

    def handle_data(self, data):
        if self.cell:
            self.text += data

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell:
            self.current.append(" ".join(self.text.split()))
            self.cell = False
        elif tag == "tr" and self.row:
            if self.current:
                self.rows.append(self.current)
            self.row = False
        elif tag == "table" and self.table:
            self.table = False


def write_csv(name, rows, fields):
    """Write deterministic UTF-8 CSV to a new v2 output area."""
    with (OUT / name).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def parse_role(value, entity_type, category):
    """Interpret only role words and strength labels present in the FDA cell."""
    lower = value.casefold()
    role = "inhibitor" if "inhibitor" in lower else "inducer" if "inducer" in lower else "substrate" if "substrate" in lower else ""
    if not role:
        return "", "", ""
    strength = next((x for x in ("strong", "moderate", "weak") if x in lower), "")
    if entity_type == "enzyme":
        enzyme_match = re.search(r"(?<![a-z0-9])(\d[a-z0-9]+)(?![a-z0-9])", lower)
        entity = "CYP" + enzyme_match.group(1).upper() if enzyme_match else ""
    else:
        entity = re.sub(r"\s+(inhibitor|inducer|substrate).*", "", value, flags=re.I).strip(" ;")
        entity = re.sub(r"^transport(?:er)?\s+", "", entity, flags=re.I).strip()
    return role, strength, entity


def main():
    """Build provenance-preserving mechanism tables from verified local sources."""
    if not HTML.is_file():
        raise SystemExit("FDA source HTML missing; M3 cannot run without the verified table.")
    OUT.mkdir(parents=True, exist_ok=True)
    resolver = IdentityResolverV2()
    # The source-backed test-name extraction excludes the FDA table's labeled non-drug substances.
    with (ROOT / "tests/data/name_list.csv").open("r", encoding="utf-8-sig", newline="") as stream:
        allowed_drug_names = {r["input_name"].casefold() for r in csv.DictReader(stream)}
    parser = FirstTable()
    parser.feed(HTML.read_text(encoding="utf-8"))
    if not parser.rows or parser.rows[0][0] != "Drug or Other Substance":
        raise SystemExit("FDA table headers do not match the verified parser contract.")
    headers = parser.rows[0]
    role_cols = {
        "enzyme": {"CYP Strg INH": "strong inhibitor", "CYP Mod INH": "moderate inhibitor", "CYP WK INH": "weak inhibitor",
                   "CYP Strg IND": "strong inducer", "CYP Mod IND": "moderate inducer", "CYP WK IND": "weak inducer",
                   "CYP SENS SUB": "substrate", "CYP Mod SENS SUB": "moderate substrate"},
        "transporter": {"TRNSP INH": "inhibitor", "TRNSP SUB": "substrate"},
    }
    enzyme_rows, transporter_rows, unresolved, conflicts = [], [], [], []
    source_example_count = 0
    unresolved_names = set()
    role_seen = defaultdict(set)
    for row_num, row in enumerate(parser.rows[1:], 1):
        if len(row) != len(headers) or not row[0] or row[0].casefold().startswith("strong"):
            continue
        source_example_count += 1
        # Ignore the FDA table's five non-drug substances using its actual labels.
        clean = re.sub(r"\d+$", "", row[0]).strip()
        if clean.casefold() not in allowed_drug_names:
            continue
        resolution = resolver.resolve(clean)
        if resolution["status"] != "RESOLVED":
            unresolved.append({"source_id": SOURCE_ID, "source_record_id": f"FDA_TABLE1_ROW_{row_num:03}", "source_name": clean,
                               "identity_status": resolution["status"], "reason": resolution.get("reason", ""), "source_url": FDA_URL})
            unresolved_names.add(clean)
            continue
        drug_id = resolution["canonical_drug_id"]
        for idx, header in enumerate(headers[1:], 1):
            if not row[idx]:
                continue
            category = next((typ for typ, cols in role_cols.items() if header in cols), "")
            if not category:
                continue
            # Keep multiple semicolon-delimited enzyme entries as separate source-backed facts.
            pieces = [p.strip() for p in row[idx].split(";") if p.strip()]
            for piece in pieces:
                role, strength, entity = parse_role(piece, category, role_cols[category][header])
                if not role or not entity:
                    continue
                record_id = f"FDA_TABLE1_ROW_{row_num:03}:{header}:{len(enzyme_rows)+len(transporter_rows)+1:04}"
                record = {"drug_id": drug_id, "entity_type": category, "entity": entity, "role": role,
                          "strength": strength, "is_prodrug_activation": "", "source_id": SOURCE_ID,
                          "evidence_level": "A", "source_record_id": record_id, "source_name": clean,
                          "source_text": piece, "source_url": FDA_URL}
                (enzyme_rows if category == "enzyme" else transporter_rows).append(record)
                role_seen[(drug_id, category, entity)].add(role)
    for (drug_id, typ, entity), roles in sorted(role_seen.items()):
        if "inhibitor" in roles and "inducer" in roles:
            conflicts.append({"drug_id": drug_id, "entity_type": typ, "entity": entity,
                              "source_a": SOURCE_ID, "role_a": "inhibitor", "source_b": SOURCE_ID,
                              "role_b": "inducer", "resolution": "UNRESOLVED_SOURCE_CONFLICT"})

    # Existing Phase 5 canonical target links are the only locally available target source.
    targets = []
    with (ROOT / "datasets/integrated/drug_targets.csv").open("r", encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            if not row.get("canonical_drug_id") or not row.get("target_id"):
                continue
            targets.append({"drug_id": row["canonical_drug_id"], "target_id": row["target_id"],
                            "target_name": row.get("target_name", ""), "action": row.get("action", ""),
                            "source_id": "DRUGBANK_PHASE5_TARGETS", "evidence_level": "B",
                            "source_record_id": row.get("target_evidence_id", ""),
                            "provenance": row.get("provenance", "")})
    write_csv("drug_enzyme_role.csv", enzyme_rows, ["drug_id", "entity_type", "entity", "role", "strength", "is_prodrug_activation", "source_id", "evidence_level", "source_record_id", "source_name", "source_text", "source_url"])
    write_csv("drug_transporter_role.csv", transporter_rows, ["drug_id", "entity_type", "entity", "role", "strength", "is_prodrug_activation", "source_id", "evidence_level", "source_record_id", "source_name", "source_text", "source_url"])
    write_csv("drug_target_action.csv", targets, ["drug_id", "target_id", "target_name", "action", "source_id", "evidence_level", "source_record_id", "provenance"])
    write_csv("drug_atc.csv", [], ["drug_id", "atc_code", "source_id", "evidence_level", "source_record_id"])
    write_csv("drug_category.csv", [], ["drug_id", "category", "source_id", "evidence_level", "source_record_id"])
    write_csv("unresolved_fda_identities.csv", unresolved, ["source_id", "source_record_id", "source_name", "identity_status", "reason", "source_url"])
    write_csv("conflicts.csv", conflicts, ["drug_id", "entity_type", "entity", "source_a", "role_a", "source_b", "role_b", "resolution"])
    enzymes = {r["drug_id"] for r in enzyme_rows}
    transporters = {r["drug_id"] for r in transporter_rows}
    report = ["# Phase 10 M3 mechanism source build", "", f"FDA source example rows (excluding legend): {source_example_count}; derived enzyme/transporter role records: {len(enzyme_rows)+len(transporter_rows)} across {len(enzymes | transporters)} unique canonical medicines.",
              f"FDA enzyme roles: {len(enzyme_rows)} rows / {len(enzymes)} drugs; transporter roles: {len(transporter_rows)} rows / {len(transporters)} drugs.",
              f"Existing DrugBank-derived target links: {len(targets)} rows / {len({r['drug_id'] for r in targets})} canonical drugs.",
              f"FDA-name identity records not uniquely resolved: {len(unresolved)} (distinct names: {len(unresolved_names)}). Conflicts recorded: {len(conflicts)}.",
              "DrugBank full mechanism data is absent. ATC and source-defined category tables are header-only because no authoritative source file is present; R4 and R5 are therefore data-disabled.",
              "The FDA page describes the examples as non-comprehensive. Its non-drug examples are excluded from mechanism roles using the source-backed FDA test-name list.",
              "No prodrug-activation flags were inferred: the FDA examples table does not state this property. FDA source metadata such as license/release remains UNVERIFIED in datasets/external/SOURCES.md.", ""]
    (OUT / "mechanism_report.md").write_text("\n".join(report), encoding="utf-8")
    print("\n".join(report[2:]))


if __name__ == "__main__":
    main()
