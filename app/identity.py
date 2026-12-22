"""Exact RxNorm identity lookup for v2, isolated from frozen Phase 4.1."""
from __future__ import annotations

import csv
import unicodedata
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LOOKUP = ROOT / "datasets" / "identity" / "identity_lookup.csv"


def normalize_name(value: str) -> str:
    """Normalize Unicode, case, and whitespace only; never perform fuzzy matching."""
    value = unicodedata.normalize("NFC", value).strip().casefold()
    return " ".join(value.split())


def read_rows(path: Path) -> list[dict[str, str]]:
    """Read a generated identity table without coercing source string values."""
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


class IdentityResolverV2:
    """Serve exact aliases from a precomputed lookup instead of loading raw RRF files."""

    def __init__(self, lookup_path: Path = DEFAULT_LOOKUP):
        self.rows = read_rows(lookup_path)
        self.by_name: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in self.rows:
            self.by_name[row["normalized_name"]].append(row)

    def resolve(self, name: str) -> dict[str, object]:
        """Return a single canonical result, explicit ambiguity, or unresolved status."""
        normalized = normalize_name(name)
        candidates = self.by_name.get(normalized, [])
        if not candidates:
            return {"input": name, "status": "UNRESOLVED", "reason": "NO_EXACT_RXNORM_TERM"}

        statuses = {row["resolution_status"] for row in candidates}
        canonical = {item for row in candidates for item in row["canonical_drug_ids"].split(" || ") if item}
        matched = sorted({row["matched_string"] for row in candidates if row.get("matched_string")})
        if "AMBIGUOUS" in statuses or len(canonical) > 1:
            status = "AMBIGUOUS"
            reason = "MULTIPLE_EXACT_CANDIDATES_OR_INGREDIENTS"
        elif "UNRESOLVED" in statuses or len(canonical) != 1:
            status = "UNRESOLVED"
            reason = next((row["reason"] for row in candidates if row.get("reason")), "NO_UNIQUE_CANONICAL_BRIDGE")
        else:
            status = "RESOLVED"
            reason = "EXACT_RXNORM_TERM_AND_PHASE4_CANONICAL_BRIDGE"
        return {
            "input": name,
            "normalized_input": normalized,
            "matched_string": " || ".join(matched),
            "canonical_drug_id": next(iter(canonical)) if status == "RESOLVED" else "",
            "status": status,
            "reason": reason,
            "rxnorm_concept_ids": " || ".join(sorted({item for row in candidates for item in row["rxcui_ids"].split(" || ") if item})),
            "ingredient_rxcui_ids": " || ".join(sorted({item for row in candidates for item in row["ingredient_rxcui_ids"].split(" || ") if item})),
            "term_types": " || ".join(sorted({item for row in candidates for item in row["term_types"].split(" || ") if item})),
            "source_record_ids": " || ".join(sorted({item for row in candidates for item in row["source_record_ids"].split(" || ") if item})),
        }

    def suggest(self, prefix: str, limit: int = 8) -> list[dict[str, str]]:
        """Return deterministically ordered exact-prefix suggestions for the UI."""
        normalized = normalize_name(prefix)
        if not normalized or limit <= 0:
            return []
        matches = []
        for key in sorted(self.by_name):
            if not key.startswith(normalized):
                continue
            resolved = self.resolve(key)
            if resolved["status"] == "RESOLVED":
                row = self.by_name[key][0]
                term_types = str(resolved["term_types"])
                type_set = set(term_types.split(" || "))
                # Ingredient terms should appear before the many dose/formulation variants.
                term_rank = 0 if "IN" in type_set else 1 if "PIN" in type_set else 2 if "BN" in type_set else 3
                matches.append((term_rank, len(key), key, {
                    "matched_string": row["matched_string"],
                    "canonical_drug_id": str(resolved["canonical_drug_id"]),
                    "term_types": term_types,
                    "source_id": row["source_id"],
                    "source_record_ids": str(resolved["source_record_ids"]),
                }))
        matches.sort(key=lambda item: (item[0], item[1], item[2]))
        return [item[3] for item in matches[:limit]]
