"""Create read-only schema, row-count, duplicate, and provenance audits.

The script reports source gaps; it never downloads, edits, or rebuilds datasets.
Run from any directory with ``python -B scripts/audit_data_integrity.py``.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "datasets"
MANIFEST = DATA / "external" / "source_manifest.csv"
REPORT_CSV = ROOT / "docs" / "data_integrity_audit.csv"
REPORT_MD = ROOT / "docs" / "data_integrity_report.md"

DDINTER_URL = "https://ddinter2.scbdd.com/download/"
DRUGBANK_URL = "https://portal.drugbank.com/releases/"
RXNORM_URL = "https://download.nlm.nih.gov/rxnorm/RxNorm_full_prescribe_10052026.zip"


def _spec(path: str, source: str, url: str, *, header: tuple[str, ...] | None = None,
          fields: int | None = None, required: tuple[str, ...] = (),
          pair: tuple[str, str] | None = None, severity: str = "",
          identifiers: dict[str, str] | None = None) -> dict[str, Any]:
    return {"path": path, "source": source, "url": url, "header": header,
            "fields": fields if fields is not None else len(header or ()),
            "required": required, "pair": pair, "severity": severity,
            "identifiers": identifiers or {}}


EXPECTED_FILES = [
    *[_spec(f"datasets/ddinter2.0/ddinter_downloads_code_{code}.csv", "DDInter 2.0", DDINTER_URL,
            header=("DDInterID_A", "Drug_A", "DDInterID_B", "Drug_B", "Level"),
            required=("DDInterID_A", "Drug_A", "DDInterID_B", "Drug_B", "Level"),
            pair=("DDInterID_A", "DDInterID_B"), severity="Level",
            identifiers={"DDInterID_A": r"DDInter\d+", "DDInterID_B": r"DDInter\d+"})
      for code in "ABDHLPRV"],
    _spec("datasets/drugbank/drug_interactions_clean.csv", "DrugBank-derived local table", DRUGBANK_URL,
          header=("drugbank_id", "drug_name", "interacting_drugbank_id", "interacting_drug_name", "description"),
          required=("drugbank_id", "drug_name", "interacting_drugbank_id", "interacting_drug_name"),
          pair=("drugbank_id", "interacting_drugbank_id"),
          identifiers={"drugbank_id": r"DB\d+", "interacting_drugbank_id": r"DB\d+"}),
    _spec("datasets/drugbank/drug_metadata_clean.csv", "DrugBank-derived local table", DRUGBANK_URL,
          header=("drugbank_id", "drug_name", "description", "indication", "mechanism"),
          required=("drugbank_id", "drug_name"), identifiers={"drugbank_id": r"DB\d+"}),
    _spec("datasets/drugbank/drug_targets_clean.csv", "DrugBank-derived local table", DRUGBANK_URL,
          header=("drugbank_id", "drug_name", "target_id", "target_name", "action"),
          required=("drugbank_id", "target_id"), identifiers={"drugbank_id": r"DB\d+"}),
    _spec("datasets/rxnorm/RXNCONSO.csv", "RxNorm-derived local extract", RXNORM_URL, fields=18),
    _spec("datasets/rxnorm/RXNREL.csv", "RxNorm-derived local extract", RXNORM_URL, fields=16),
    _spec("datasets/rxnorm/RXNSAT.csv", "RxNorm-derived local extract", RXNORM_URL, fields=13),
]

CSV_FIELDS = ("record_type", "source", "path", "status", "source_url", "version", "license",
              "header", "expected_fields", "observed_field_counts", "row_count", "malformed_rows",
              "missing_required_values", "malformed_identifiers", "exact_duplicate_rows", "repeated_unordered_pairs",
              "unexpected_severity_values", "sha256", "notes")


def sha256_file(path: Path) -> str:
    """Hash a file in bounded memory."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def audit_file(path: Path, spec: dict[str, Any]) -> dict[str, Any]:
    """Inspect one local CSV without rewriting it or trusting its filename."""
    result: dict[str, Any] = {key: "" for key in CSV_FIELDS}
    result.update({"record_type": "project_file", "source": spec["source"],
                   "path": path.relative_to(ROOT).as_posix(), "source_url": spec["url"],
                   "expected_fields": spec["fields"], "row_count": 0, "malformed_rows": 0,
                   "missing_required_values": 0, "malformed_identifiers": 0, "exact_duplicate_rows": 0,
                   "repeated_unordered_pairs": 0, "unexpected_severity_values": ""})
    if not path.is_file():
        result.update(status="MISSING", notes="Expected input is absent; no inference or replacement was made.")
        return result

    result["sha256"] = sha256_file(path)
    expected_header = spec.get("header")
    expected_fields = int(spec["fields"])
    field_counts: dict[int, int] = {}
    required_indexes: list[int] = []
    identifier_indexes: list[tuple[int, re.Pattern[str]]] = []
    pair_indexes: tuple[int, int] | None = None
    severity_index: int | None = None
    exact_hashes: set[bytes] = set()
    repeated_pairs: set[tuple[str, str]] = set()
    severity_values: set[str] = set()
    exact_duplicates = 0
    repeated_pair_count = 0
    missing_required = 0
    malformed_identifiers = 0
    malformed = 0
    row_count = 0
    observed_header: list[str] = []
    header_ok = True

    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        if expected_header is not None:
            try:
                observed_header = next(reader)
            except StopIteration:
                observed_header = []
            result["header"] = json.dumps(observed_header, ensure_ascii=False)
            header_ok = tuple(observed_header) == tuple(expected_header)
            if header_ok:
                positions = {name: index for index, name in enumerate(observed_header)}
                required_indexes = [positions[name] for name in spec["required"] if name in positions]
                identifier_indexes = [(positions[name], re.compile(pattern))
                                      for name, pattern in spec["identifiers"].items() if name in positions]
                pair_columns = spec.get("pair")
                if pair_columns and all(name in positions for name in pair_columns):
                    pair_indexes = (positions[pair_columns[0]], positions[pair_columns[1]])
                severity_name = spec.get("severity")
                if severity_name and severity_name in positions:
                    severity_index = positions[severity_name]
        else:
            result["header"] = "<no header; fixed-width extract>"

        for row in reader:
            row_count += 1
            field_counts[len(row)] = field_counts.get(len(row), 0) + 1
            if len(row) != expected_fields:
                malformed += 1
                continue
            if required_indexes and any(not row[index].strip() for index in required_indexes):
                missing_required += 1
            if identifier_indexes and any(row[index].strip() and not pattern.fullmatch(row[index].strip())
                                          for index, pattern in identifier_indexes):
                malformed_identifiers += 1
            encoded_row = json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            row_hash = hashlib.sha256(encoded_row).digest()
            if row_hash in exact_hashes:
                exact_duplicates += 1
            else:
                exact_hashes.add(row_hash)
            if pair_indexes:
                left, right = (row[index].strip() for index in pair_indexes)
                if left and right:
                    pair_key = tuple(sorted((left, right)))
                    if pair_key in repeated_pairs:
                        repeated_pair_count += 1
                    else:
                        repeated_pairs.add(pair_key)
            if severity_index is not None:
                severity_values.add(row[severity_index].strip())

    result["row_count"] = row_count
    result["malformed_rows"] = malformed
    result["missing_required_values"] = missing_required
    result["malformed_identifiers"] = malformed_identifiers
    result["exact_duplicate_rows"] = exact_duplicates
    result["repeated_unordered_pairs"] = repeated_pair_count
    result["observed_field_counts"] = json.dumps({str(k): v for k, v in sorted(field_counts.items())})
    if severity_index is not None:
        allowed = {"Major", "Moderate", "Minor", "Unknown"}
        unexpected = sorted(value for value in severity_values if value not in allowed)
        result["unexpected_severity_values"] = json.dumps(unexpected, ensure_ascii=False)
    else:
        result["unexpected_severity_values"] = "[]"

    notes: list[str] = []
    if not header_ok:
        notes.append("Header differs from the declared table schema.")
    if malformed:
        notes.append("One or more records have an unexpected field count.")
    if missing_required:
        notes.append("One or more required fields are empty.")
    if malformed_identifiers:
        notes.append("One or more source identifiers do not match the declared identifier pattern.")
    if exact_duplicates:
        notes.append("Exact duplicate rows were counted; inspect source semantics before deduplication.")
    if repeated_pair_count:
        notes.append("Repeated unordered pairs may represent multiple source records or reciprocal entries.")
    if result["unexpected_severity_values"] != "[]":
        notes.append("Severity values outside the declared DDInter categories were found.")
    if spec["source"].startswith("DrugBank"):
        notes.append("Local table is not authenticated to an official DrugBank release or license.")
    if spec["source"].startswith("RxNorm"):
        notes.append("Small local extract; not a complete RxNorm release. Source lineage is not independently verified.")
    failed = ((not header_ok) or bool(malformed) or bool(missing_required) or bool(malformed_identifiers)
              or result["unexpected_severity_values"] != "[]")
    result["status"] = "SCHEMA_FAIL" if failed else "PRESENT_SCHEMA_CHECKED"
    result["notes"] = " ".join(notes)
    return result


def audit_manifest() -> list[dict[str, Any]]:
    """Check locally declared external-source paths; do not retrieve anything."""
    rows: list[dict[str, Any]] = []
    if not MANIFEST.is_file():
        return [{"record_type": "manifest", "source": "source_manifest.csv", "path": "datasets/external/source_manifest.csv",
                 "status": "MANIFEST_MISSING", "notes": "No source manifest was found."}]
    with MANIFEST.open("r", encoding="utf-8-sig", newline="") as stream:
        for item in csv.DictReader(stream):
            relative = (item.get("relative_path") or "").strip()
            folder = (item.get("source_directory") or "").strip()
            entry: dict[str, Any] = {key: "" for key in CSV_FIELDS}
            entry.update(record_type="external_manifest", source=item.get("source_id", ""),
                         source_url=item.get("official_url", ""), version=item.get("version", ""),
                         license=item.get("license", ""))
            if not relative and item.get("verification_status") == "NOT_PRESENT":
                entry.update(path=f"datasets/external/{folder}", status="NOT_PRESENT_UNVERIFIED",
                             notes="Manifest records no local source file; release and license remain as stated in the manifest.")
            elif folder not in {"fda_cyp", "drugbank_full", "rxnorm_full"}:
                entry.update(path=relative, status="MANIFEST_PATH_REJECTED", notes="Source directory is outside the manifest allowlist.")
            else:
                candidate = (DATA / "external" / folder / relative).resolve()
                external_root = (DATA / "external" / folder).resolve()
                if external_root not in candidate.parents:
                    entry.update(path=relative, status="MANIFEST_PATH_REJECTED", notes="Manifest path escapes its source directory.")
                elif not candidate.is_file():
                    entry.update(path=candidate.relative_to(ROOT).as_posix(), status="SOURCE_MISSING",
                                 notes="Manifest-declared source file is absent; a prior verification claim was not repeated.")
                else:
                    digest = sha256_file(candidate)
                    expected = (item.get("sha256") or "").strip().lower()
                    entry.update(path=candidate.relative_to(ROOT).as_posix(), sha256=digest,
                                 status="HASH_MATCH" if expected and digest == expected else "HASH_MISMATCH_OR_UNVERIFIED",
                                 notes="Hash compared with the repository manifest; availability does not authenticate license or source authority.")
            rows.append(entry)
    return rows


def run_audit() -> tuple[list[dict[str, Any]], list[str]]:
    """Audit the declared input inventory and external-source manifest."""
    rows = [audit_file(ROOT / spec["path"], spec) for spec in EXPECTED_FILES]
    expected_paths = {spec["path"] for spec in EXPECTED_FILES}
    for folder in (DATA / "ddinter2.0", DATA / "drugbank", DATA / "rxnorm"):
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.csv")):
            relative = path.relative_to(ROOT).as_posix()
            if relative in expected_paths:
                continue
            extra: dict[str, Any] = {key: "" for key in CSV_FIELDS}
            extra.update(record_type="unlisted_project_file", source=folder.name,
                         path=relative, status="UNDECLARED_LOCAL_FILE", sha256=sha256_file(path),
                         notes="Local table is outside the declared expected-file list; retained and not treated as authenticated input.")
            rows.append(extra)
    rows.extend(audit_manifest())
    missing = [row["path"] for row in rows if row.get("status") in {"MISSING", "SOURCE_MISSING"}]
    failures = [row["path"] for row in rows if row.get("status") == "SCHEMA_FAIL"]
    return rows, missing + failures


def write_reports(rows: list[dict[str, Any]], issues: list[str]) -> None:
    """Write new audit reports only; preserve every input and prior report."""
    REPORT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with REPORT_CSV.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    present = sum(row.get("status") == "PRESENT_SCHEMA_CHECKED" for row in rows)
    missing = sum(row.get("status") in {"MISSING", "SOURCE_MISSING"} for row in rows)
    schema_fail = sum(row.get("status") == "SCHEMA_FAIL" for row in rows)
    lines = ["# GBDIRSS data integrity audit", "", "Audit mode: read-only inputs; only this report pair was created.",
             "Missing source files remain missing and were not replaced.", "",
             f"- Inventory records: {len(rows)}", f"- Present files with valid declared schema: {present}",
             f"- Missing declared files: {missing}", f"- Schema failures: {schema_fail}", "",
             "## File results", "", "| Status | Source | Path | Rows | Notes |", "|---|---|---|---:|---|"]
    for row in rows:
        note = str(row.get("notes", "")).replace("|", "\\|").replace("\n", " ")
        row_count = row.get("row_count", "")
        lines.append(f"| {row.get('status', '')} | {row.get('source', '')} | `{row.get('path', '')}` | {row_count} | {note} |")
    lines.extend(["", "## Interpretation", "",
                  "A matching local hash establishes byte identity only against the supplied manifest value. It does not independently authenticate a source, release, license, or clinical meaning.",
                  "Repeated unordered drug pairs are counted, not discarded: they may represent reciprocal records or distinct source evidence.",
                  "The audit does not infer negative interactions from absent rows and does not modify source or generated research tables.", ""])
    REPORT_MD.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="return non-zero when files are missing or schemas fail")
    args = parser.parse_args()
    rows, issues = run_audit()
    write_reports(rows, issues)
    print(f"Wrote {REPORT_CSV.relative_to(ROOT)} and {REPORT_MD.relative_to(ROOT)}")
    print(f"Missing or schema-failing inventory items: {len(issues)}")
    if args.check and issues:
        for path in issues:
            print(f"ISSUE: {path}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
