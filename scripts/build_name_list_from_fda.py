"""Build the identity name test list from the captured official FDA table."""
from __future__ import annotations

import csv
import re
import unicodedata
from collections import OrderedDict
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCE_ID = "FDA_CYP_EXAMPLES_20261009"
SOURCE_URL = "https://www.fda.gov/drugs/drug-interactions-labeling/healthcare-professionals-fdas-examples-drugs-interact-cyp-enzymes-and-transporter-systems"
SOURCE_HTML = ROOT / "datasets" / "external" / "fda_cyp" / "fda_examples_cyp_transporters.html"
OUTPUT = ROOT / "tests" / "data" / "name_list.csv"


class FirstTableRows(HTMLParser):
    """Read data rows from the first table and stop at its legend."""

    def __init__(self):
        super().__init__()
        self.table_depth = 0
        self.first_table_seen = False
        self.rows: list[list[str]] = []
        self.current_cells: list[str] | None = None
        self.current_cell: list[str] | None = None
        self.superscript_depth = 0
        self.legend_started = False

    def handle_starttag(self, tag, attrs):
        # Keep only the first source table, not later explanatory tables.
        if tag == "table":
            self.table_depth += 1
            self.first_table_seen = True
        elif self.first_table_seen and self.table_depth == 1 and tag == "tr":
            self.current_cells = []
        elif self.first_table_seen and self.table_depth == 1 and tag in {"td", "th"} and self.current_cells is not None:
            self.current_cell = []
        elif self.first_table_seen and tag == "sup":
            self.superscript_depth += 1

    def handle_data(self, data):
        # Superscript footnote numbers are annotations, not part of medicine names.
        if self.current_cell is not None and self.superscript_depth == 0:
            self.current_cell.append(data)

    def handle_endtag(self, tag):
        # Close cells and rows while preserving the source's first-column order.
        if tag == "sup" and self.superscript_depth:
            self.superscript_depth -= 1
        elif self.first_table_seen and self.table_depth == 1 and tag in {"td", "th"} and self.current_cell is not None:
            self.current_cells.append(" ".join(" ".join(self.current_cell).split()))
            self.current_cell = None
        elif self.first_table_seen and self.table_depth == 1 and tag == "tr" and self.current_cells is not None:
            first = self.current_cells[0].casefold() if self.current_cells else ""
            if first == "potency category":
                self.legend_started = True
            elif not self.legend_started and first and first != "drug or other substance":
                self.rows.append(self.current_cells)
            self.current_cells = None
        elif tag == "table" and self.table_depth:
            self.table_depth -= 1


def normalize_name(value: str) -> str:
    """Apply spacing and Unicode case normalization without fuzzy matching."""
    value = unicodedata.normalize("NFC", value).replace("\u2019", "'").replace("\ufffd", "'")
    return " ".join(value.strip().casefold().split())


def clean_name(value: str) -> str:
    """Remove trailing source footnote digits while preserving the drug text."""
    return re.sub(r"\s+\d+(?:\s*,\s*\d+)*\s*$", "", value).strip()


def source_rows() -> list[list[str]]:
    """Parse and validate the locally captured FDA table before generating tests."""
    parser = FirstTableRows()
    parser.feed(SOURCE_HTML.read_text(encoding="utf-8", errors="replace"))
    if not parser.legend_started or len(parser.rows) != 245:
        raise RuntimeError(f"Expected 245 FDA table rows before the legend; found {len(parser.rows)}.")
    return parser.rows


def build() -> int:
    """Write unique medicine names with source-row provenance to the test file."""
    excluded_non_medicines = {
        "st. john's wort", "curcumin", "diosmin", "tobacco (smoking)", "grapefruit juice",
    }
    unique: OrderedDict[str, dict[str, str]] = OrderedDict()
    for row_number, row in enumerate(source_rows(), start=1):
        name = clean_name(row[0])
        key = normalize_name(name)
        if not key or key in excluded_non_medicines:
            continue
        record_id = f"FDA_TABLE1_ROW_{row_number:03d}"
        if key in unique:
            previous = unique[key]
            previous["source_record_ids"] += f" || {record_id}"
        else:
            unique[key] = {
                "input_name": name,
                "source_id": SOURCE_ID,
                "source_record_ids": record_id,
                "source_url": SOURCE_URL,
            }

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("w", encoding="utf-8", newline="") as stream:
        fields = ["input_name", "source_id", "source_record_ids", "source_url"]
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(unique.values())
    print(f"Built {len(unique)} unique FDA-sourced medicine-name tests at {OUTPUT.relative_to(ROOT)}.")
    return len(unique)


if __name__ == "__main__":
    build()
