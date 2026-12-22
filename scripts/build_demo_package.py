"""Run the five presentation cases through the actual JSON request handler."""
from __future__ import annotations

import json
import hashlib
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.analysis_service import AnalysisServiceV2
from app.api import handle_json_request
from app.data_layer import DataLayerV2


SCENARIOS = [
    ("01_major_with_mechanism", ["Nortriptyline", "Vemurafenib"], "Documented Major pair with an R1 source-linked mechanism chain."),
    ("02_local_source_only", ["Abacavir", "Leuprolide"], "Source-reported-only pair; local DrugBank-derived origin is not authenticated."),
    ("03_no_record", ["Metformin", "Midazolam"], "No matching record in the loaded sources; this is not a safety conclusion."),
    ("04_five_medicine_regimen", ["Ivosidenib", "Ketoconazole", "Metformin", "Lisinopril", "Atorvastatin"], "Five-medicine regimen showing all ten unordered pairs and the computed review-priority summary."),
    ("05_unresolved_identity", ["Tofacitinib", "Unrecognized test name"], "Unresolved identity remains explicit and the pair abstains from evidence assessment."),
]


def main() -> int:
    """Save timestamped request/response JSON and quote it into the demo script."""
    service = AnalysisServiceV2(DataLayerV2())
    service_name = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    git_status = subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True)
    runtime_files = ["app/analysis_service.py", "app/api.py", "app/data_layer.py",
                     "app/verdicts.py", "pipeline/mechanism/current_rules.py", "frontend/app.js",
                     "frontend/index.html", "frontend/styles.css"]
    source_hashes = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in runtime_files}
    generated = datetime.now(timezone.utc).replace(microsecond=0)
    cases = []
    for scenario_id, medicines, speaking_point in SCENARIOS:
        request = {"medicines": medicines}
        status, response = handle_json_request(json.dumps(request, ensure_ascii=False).encode("utf-8"), service)
        if status != 200 or response.get("status") != "success":
            raise SystemExit(f"Demo case {scenario_id} did not return HTTP 200 success: {status}")
        cases.append({"scenario_id": scenario_id, "speaking_point": speaking_point,
                      "request": request, "http_status": status, "response": response})

    by_id = {case["scenario_id"]: case for case in cases}
    major_pair = by_id["01_major_with_mechanism"]["response"]["pairs"][0]
    if major_pair.get("verdict") != "DOCUMENTED" or major_pair.get("severity") != "Major" or not major_pair.get("mechanism_chain"):
        raise SystemExit("The selected major-with-mechanism case no longer meets its scenario contract.")
    if by_id["02_local_source_only"]["response"]["pairs"][0].get("verdict") != "SOURCE_REPORTED_ONLY":
        raise SystemExit("The selected local-source-only case no longer meets its scenario contract.")
    if by_id["03_no_record"]["response"]["pairs"][0].get("verdict") != "NO_RECORD_FOUND":
        raise SystemExit("The selected no-record case no longer meets its scenario contract.")
    regimen = by_id["04_five_medicine_regimen"]["response"]
    if regimen["regimen"].get("pair_count") != 10:
        raise SystemExit("The five-medicine case did not produce ten pairs.")
    if by_id["05_unresolved_identity"]["response"]["pairs"][0].get("verdict") != "CANNOT_ASSESS":
        raise SystemExit("The final unresolved-identity case no longer meets its scenario contract.")

    output_dir = ROOT / "demo" / "outputs"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{generated.strftime('%Y%m%dT%H%M%SZ')}_{service_name[:12]}.json"
    output_path.write_text(json.dumps({"generated_at_utc": generated.isoformat(), "git_commit": service_name,
                                       "working_tree_clean": not bool(git_status.strip()),
                                       "runtime_source_sha256": source_hashes,
                                       "cases": cases}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = ["# GBDIRSS v2 college demonstration", "",
             f"Output file: `{output_path.relative_to(ROOT).as_posix()}`", f"Git HEAD: `{service_name}`",
             f"Working tree clean at generation: `{not bool(git_status.strip())}`", "",
             "## Opening", "",
             "This is a local, non-clinical evidence-review prototype. It reports records and deterministic mechanism matches from the bundled tables; missing evidence remains uncertain.", ""]
    for index, case in enumerate(cases, 1):
        result = case["response"]
        lines += [f"## Scenario {index}: {case['scenario_id'].replace('_', ' ').title()}", "",
                  f"Type these exact inputs: `{json.dumps(case['request']['medicines'], ensure_ascii=False)}`", "",
                  "The response returned HTTP `200`; the screen should show:", ""]
        for pair in result.get("pairs", []):
            lines.append(f"- Pair `{pair['pair'][0]} + {pair['pair'][1]}`: `{pair['verdict']}`; summary `{pair['summary']}`.")
            for flag in pair.get("mechanism_chain") or []:
                lines.append(f"  - XAI `{flag.get('rule_id')}` / `{flag.get('rule_type')}`: `{flag.get('summary')}`.")
        if len(result.get("pairs", [])) > 1:
            summary = result["regimen"]
            lines.append(f"- Regimen from saved response: `{summary['pair_count']}` pairs; review-priority medicine `{summary.get('review_priority_drug')}`; verdict counts `{json.dumps(summary.get('verdict_counts', {}), sort_keys=True)}`.")
        lines += ["", f"Speaking point: {case['speaking_point']}", ""]
    lines += ["## Closing", "",
              "The system abstains when identity or evidence is unavailable. A missing record is not proof of no interaction, and the interface does not estimate patient harm or recommend a treatment change.", "",
              "## Provenance note", "",
              "Each saved response came from the `handle_json_request` JSON API handler and contains the request ID and UTC generation timestamp. The API was called in-process for deterministic packaging; browser HTTP serving is checked separately in the final manual test. Git HEAD is recorded with an explicit working-tree flag, and SHA-256 values identify the active runtime files used at generation. The local DrugBank-derived evidence remains unauthenticated and is labeled accordingly.", ""]
    (ROOT / "demo" / "DEMO_SCRIPT.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {len(cases)} actual JSON-handler responses to {output_path.relative_to(ROOT)}")
    print(f"Wrote {ROOT / 'demo' / 'DEMO_SCRIPT.md'}")
    print(f"Git commit: {service_name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
