"""Evaluate only verified gold rows against a prediction CSV; never fill missing labels."""
from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def rows(path):
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def evaluate(gold, predictions):
    """Return split metrics with explicit denominators for verified labels only."""
    prediction_by_id = {r.get("pair_id", ""): r for r in predictions}
    report = {}
    for split in ("dev", "test"):
        eligible = [r for r in gold if r.get("split") == split and r.get("expected_verdict") and r.get("status") == "verified"]
        matched = [(g, prediction_by_id.get(g.get("pair_id", ""), {})) for g in eligible]
        compared = [(g, p) for g, p in matched if p.get("predicted_verdict")]
        agreement = sum(g["expected_verdict"] == p.get("predicted_verdict") for g, p in compared)
        mechanism = [(g, p) for g, p in compared if g.get("expected_verdict") == "DOCUMENTED" and g.get("expected_severity") == "Major" and g.get("expected_mechanism_enzyme")]
        mechanism_explained = sum(g["expected_mechanism_enzyme"].casefold() in p.get("predicted_mechanism_enzyme", "").casefold() for g, p in mechanism)
        silent = sum(bool(p.get("predicted_mechanism_enzyme")) and not g.get("expected_mechanism_enzyme") for g, p in compared if g.get("expected_verdict"))
        false_claims = sum(any(term in " ".join(p.values()).casefold() for term in ("safe", "no risk", "zero risk", "risk-free")) for _, p in compared)
        report[split] = {"verified_gold_rows": len(eligible), "prediction_rows_matched": len(compared),
                         "verdict_agreement": f"{agreement}/{len(compared)}" if compared else "NA (no verified predictions)",
                         "major_mechanism_pairs_with_expected_enzyme": len(mechanism),
                         "major_mechanism_explained": f"{mechanism_explained}/{len(mechanism)}" if mechanism else "NA (no verified enzyme labels)",
                         "rule_fired_when_expected_silent": silent, "false_safe_claim_count": false_claims}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", type=Path, default=ROOT / "tests/gold/gold_pairs.csv")
    parser.add_argument("--predictions", type=Path, default=ROOT / "tests/gold/predictions_template.csv", help="CSV with pair_id,predicted_verdict,predicted_mechanism_enzyme")
    args = parser.parse_args()
    for split, metrics in evaluate(rows(args.gold), rows(args.predictions)).items():
        print(split)
        for key, value in metrics.items():
            print(f"  {key}: {value}")


if __name__ == "__main__":
    main()
