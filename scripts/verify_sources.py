"""Verify hashes and row counts for manually supplied external source files."""
from __future__ import annotations

import argparse
import csv
import hashlib
from html.parser import HTMLParser
import re
import sys
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
EXTERNAL = ROOT / "datasets" / "external"
MANIFEST = EXTERNAL / "source_manifest.csv"
ALLOWED_DIRS = {"fda_cyp", "drugbank_full", "rxnorm_full"}
HASH_RE = re.compile(r"^[0-9a-f]{64}$")


def sha256_file(path: Path) -> str:
    """Hash a source file incrementally so large archives do not fill memory."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def count_rows(path: Path, method: str, schema_check: str = "") -> int:
    """Count rows with an explicit, manifest-selected delimiter convention."""
    if method == "zip_members":
        with zipfile.ZipFile(path) as archive:
            if schema_check == "rxnorm_cpc_zip":
                names = {Path(name).name for name in archive.namelist()}
                required = {"RXNCONSO.RRF", "RXNREL.RRF", "RXNSAT.RRF"}
                missing = sorted(required - names)
                if missing:
                    raise ValueError(f"RxNorm archive is missing required members: {', '.join(missing)}")
                bad_member = archive.testzip()
                if bad_member:
                    raise ValueError(f"ZIP CRC failure in member {bad_member}.")
            return len(archive.infolist())
    if method in {"csv_data_rows", "tsv_data_rows", "rrf_data_rows"}:
        delimiter = {"csv_data_rows": ",", "tsv_data_rows": "\t", "rrf_data_rows": "|"}[method]
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, delimiter=delimiter)
            count = 0
            expected_columns = {"rrf_18_columns": 18, "rrf_16_columns": 16}.get(schema_check)
            for line_number, row in enumerate(reader, 1):
                if expected_columns is not None:
                    actual_columns = len(row) - int(bool(row) and row[-1] == "")
                    if actual_columns != expected_columns:
                        raise ValueError(f"Schema mismatch at row {line_number}: expected {expected_columns} RRF fields, found {actual_columns}.")
                count += 1
        return max(0, count - int(method != "rrf_data_rows"))
    if method == "physical_lines":
        with path.open("r", encoding="utf-8", errors="replace", newline="") as stream:
            return sum(1 for _ in stream)
    if method == "fda_examples_data_rows":
        class FirstTableCounter(HTMLParser):
            """Count drug rows before the FDA page's table legend starts."""
            def __init__(self):
                super().__init__()
                self.table_depth = 0
                self.first_table_seen = False
                self.data_rows = 0
                self.row = None
                self.cell = None
                self.cells = []
                self.finished = False

            def handle_starttag(self, tag, attrs):
                if tag == "table":
                    self.table_depth += 1
                    if not self.first_table_seen:
                        self.first_table_seen = True
                elif self.first_table_seen and self.table_depth == 1 and tag == "tr":
                    self.row = []
                    self.cells = []
                elif self.first_table_seen and self.table_depth == 1 and tag in {"td", "th"} and self.row is not None:
                    self.cell = []

            def handle_data(self, data):
                if self.cell is not None:
                    self.cell.append(data)

            def handle_endtag(self, tag):
                if self.first_table_seen and self.table_depth == 1 and tag in {"td", "th"} and self.cell is not None:
                    self.cells.append(" ".join(" ".join(self.cell).split()))
                    self.cell = None
                elif self.first_table_seen and self.table_depth == 1 and tag == "tr" and self.row is not None:
                    label = self.cells[0].casefold() if self.cells else ""
                    if label == "potency category":
                        self.finished = True
                    elif not self.finished and self.cells and label != "drug or other substance":
                        self.data_rows += 1
                    self.row = None
                if tag == "table" and self.table_depth:
                    self.table_depth -= 1

        parser = FirstTableCounter()
        content = path.read_text(encoding="utf-8", errors="replace")
        if schema_check == "fda_first_table":
            match = re.search(r"<table\b[^>]*>(.*?)</table\s*>", content, flags=re.I | re.S)
            header = re.search(r"<tr\b[^>]*>(.*?)</tr\s*>", match.group(1), flags=re.I | re.S) if match else None
            labels = re.findall(r"<t[hd]\b[^>]*>(.*?)</t[hd]\s*>", header.group(1), flags=re.I | re.S) if header else []
            normalized = [re.sub(r"<[^>]+>", "", label).strip().casefold() for label in labels]
            if "drug or other substance" not in normalized or not any("cyp" in label for label in normalized) or not any("trnsp" in label for label in normalized):
                raise ValueError("FDA first-table schema does not include its drug name, CYP, and transporter columns.")
        parser.feed(content)
        return parser.data_rows
    raise ValueError(f"Unsupported count_method: {method}")


def read_manifest() -> list[dict[str, str]]:
    """Read the source register without inferring missing provenance fields."""
    with MANIFEST.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def verify() -> tuple[list[str], list[str]]:
    """Compare each declared file with its recorded SHA-256 and row count."""
    errors: list[str] = []
    notes: list[str] = []
    if not MANIFEST.is_file():
        return [f"Missing source manifest: {MANIFEST.relative_to(ROOT)}"], notes

    entries = read_manifest()
    listed: set[str] = set()
    if not entries:
        errors.append("The source manifest contains no source rows.")

    for entry in entries:
        source_id = entry.get("source_id", "").strip()
        folder = entry.get("source_directory", "").strip()
        relative_path = entry.get("relative_path", "").strip()
        status = entry.get("verification_status", "").strip()
        if folder not in ALLOWED_DIRS:
            errors.append(f"{source_id or '<missing source_id>'}: unsupported source_directory {folder!r}.")
            continue
        source_root = EXTERNAL / folder
        if status == "NOT_PRESENT" and not relative_path:
            if source_root.exists() and any(p.is_file() for p in source_root.rglob("*")):
                errors.append(f"{source_id}: source files exist but the source is marked NOT_PRESENT.")
            else:
                notes.append(f"{source_id}: no external files present; source metadata remains unverified.")
            continue
        if status != "VERIFIED" or not relative_path:
            errors.append(f"{source_id}: file entry must have a path and VERIFIED status, or be a blank-path NOT_PRESENT row.")
            continue

        candidate = (source_root / relative_path).resolve()
        try:
            candidate.relative_to(source_root.resolve())
        except ValueError:
            errors.append(f"{source_id}: path escapes its declared source directory.")
            continue
        key = candidate.relative_to(ROOT).as_posix()
        if key in listed:
            errors.append(f"Duplicate manifest path: {key}")
            continue
        listed.add(key)
        if not candidate.is_file():
            errors.append(f"{source_id}: declared source file is missing: {key}")
            continue

        expected_hash = entry.get("sha256", "").strip().lower()
        expected_rows = entry.get("row_count", "").strip()
        count_method = entry.get("count_method", "").strip()
        if not HASH_RE.fullmatch(expected_hash):
            errors.append(f"{source_id}: SHA-256 must be a verified 64-character lowercase hex digest.")
            continue
        try:
            expected_count = int(expected_rows)
            schema_check = entry.get("schema_check", "").strip()
            actual_count = count_rows(candidate, count_method, schema_check)
        except (TypeError, ValueError, UnicodeError, OSError) as exc:
            errors.append(f"{source_id}: cannot verify row count ({exc}).")
            continue
        actual_hash = sha256_file(candidate)
        if actual_hash != expected_hash:
            errors.append(f"{source_id}: SHA-256 mismatch for {key}.")
        if actual_count != expected_count:
            errors.append(f"{source_id}: row-count mismatch for {key}: expected {expected_count}, found {actual_count}.")
        if actual_hash == expected_hash and actual_count == expected_count:
            schema_note = f"; schema {schema_check} passed" if entry.get("schema_check", "").strip() else "; schema UNVERIFIED"
            notes.append(f"{source_id}: verified {key} ({actual_count} rows; SHA-256 matches{schema_note}).")

    for folder in sorted(ALLOWED_DIRS):
        source_root = EXTERNAL / folder
        if source_root.exists():
            for path in source_root.rglob("*"):
                if path.is_file() and path.resolve().relative_to(ROOT).as_posix() not in listed:
                    errors.append(f"Unlisted external source file: {path.resolve().relative_to(ROOT).as_posix()}")
    return errors, notes


def main() -> int:
    """Print deterministic verification results and return a CI-friendly status."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    errors, notes = verify()
    for note in notes:
        print(f"INFO: {note}")
    for error in errors:
        print(f"FAIL: {error}", file=sys.stderr)
    if errors:
        return 1
    print(f"PASS: source manifest verified ({len(notes)} source/file record(s)).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
