"""Read-only access to source-derived Phase 10 mechanism tables."""
from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TABLE_DIR = ROOT / "datasets" / "mechanism"


def read_table(name: str) -> list[dict[str, str]]:
    """Read a generated mechanism table, returning an empty list for header-only tables."""
    path = TABLE_DIR / name
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


class MechanismStore:
    """Expose indexed source rows without changing their source-backed values."""
    def __init__(self):
        self.enzymes = read_table("drug_enzyme_role.csv")
        self.transporters = read_table("drug_transporter_role.csv")
        self.targets = read_table("drug_target_action.csv")
        self.atc = read_table("drug_atc.csv")
        self.categories = read_table("drug_category.csv")
        self.conflicts = read_table("conflicts.csv")
        self.by_drug = defaultdict(list)
        for row in self.enzymes + self.transporters + self.targets:
            if row.get("drug_id"):
                self.by_drug[row["drug_id"]].append(row)

