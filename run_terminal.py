"""Interactive terminal interface to the same evidence service as the v2 website."""
from __future__ import annotations

from typing import Callable

from app.analysis_service import AnalysisServiceV2
from app.data_layer import DataLayerV2


EXAMPLES = (
    ("Documented Major with mechanism", ("Nortriptyline", "Vemurafenib")),
    ("Local source-only evidence", ("Abacavir", "Leuprolide")),
    ("No matching record", ("Metformin", "Midazolam")),
    ("Unresolved identity", ("Tofacitinib", "Unrecognized test name")),
)


def _line(out: Callable[[str], None], char: str = "=", width: int = 66) -> None:
    """Print a simple divider for the text report."""
    out(char * width)


def _read_count(read: Callable[[str], str], out: Callable[[str], None]) -> int | None:
    """Accept only a 2–5 medicine count and support a clean exit."""
    while True:
        raw = read("How many medicines do you want to analyze? (2-5): ").strip()
        if raw.casefold() in {"q", "quit", "exit"}:
            return None
        try:
            count = int(raw)
        except ValueError:
            out("Please enter a number between 2 and 5.")
            continue
        if count not in (2, 3, 4, 5):
            out("Please enter a number between 2 and 5.")
            continue
        return count


def _print_result(result: dict, out: Callable[[str], None]) -> None:
    """Display v2 identity, evidence, mechanism, regimen, and limitation fields."""
    _line(out)
    out("ANALYSIS RESULT")
    _line(out)
    resolution = result.get("input_resolution", {})
    out("MEDICINES")
    for item in resolution.get("resolved_medicines", []):
        out(f"  {item.get('input')} -> {item.get('resolved_name')} [resolved]")
    for item in resolution.get("unresolved_medicines", []):
        out(f"  {item.get('input')} [identity unresolved]")
    for item in resolution.get("duplicate_inputs", []):
        out(f"  {item} [duplicate canonical identity]")

    if result.get("error"):
        out(f"INPUT STATUS: {result['error'].get('code')} — {result['error'].get('message')}")

    regimen = result.get("regimen", {})
    out("\nREGIMEN SUMMARY")
    out(f"  Effective medicines              : {resolution.get('effective_drug_count', 'Unavailable')}")
    out(f"  Unordered pairs                  : {regimen.get('pair_count', 0)}")
    out(f"  Evidence verdict counts          : {regimen.get('verdict_counts', {})}")
    out(f"  Highest DDInter severity         : {regimen.get('highest_observed_severity') or 'Not recorded'}")
    if regimen.get("review_priority_drug"):
        out(f"  Review-priority medicine         : {regimen['review_priority_drug']}")

    out("\nPAIRWISE RESULTS")
    for pair in result.get("pairs", []):
        name_a, name_b = pair.get("pair", ["Medicine A", "Medicine B"])
        out(f"  {name_a} + {name_b}")
        out(f"    Evidence category              : {pair.get('verdict', 'Unavailable')}")
        if pair.get("severity"):
            out(f"    DDInter severity               : {pair['severity']}")
        out(f"    Summary                        : {pair.get('summary', 'Unavailable')}")
        for flag in pair.get("mechanism_chain") or []:
            rule_type = flag.get("rule_type", flag.get("rule_id", ""))
            if rule_type == "SHARED_TARGET":
                out("    Interpretation                 : Biological overlap (shared target) - not a documented interaction")
            out(f"    Mechanism / subtype            : {flag.get('rule_id')} / {rule_type}")
            out(f"    Mechanism evidence             : {flag.get('summary')}")
            for step in flag.get("mechanism_chain", []):
                fields = [step.get("drug_name", step.get("drug_id", "")), step.get("role", ""), step.get("entity", ""),
                          step.get("source_id", ""), step.get("source_record_id", ""), step.get("source_text", ""),
                          step.get("provenance", "")]
                out("      " + " | ".join(str(value) for value in fields if value))

    out("\nLIMITATIONS")
    for limitation in result.get("limitations", []):
        out(f"  - {limitation}")
    _line(out)


def run_terminal_demo(
    service: AnalysisServiceV2 | None = None,
    read: Callable[[str], str] | None = None,
    out: Callable[[str], None] | None = None,
) -> int:
    """Collect a 2–5 medicine regimen using the same v2 service as the website."""
    read = read or input
    out = out or print
    _line(out)
    out("GBDIRSS")
    out("Graph-Based Drug Interaction Risk Screening System")
    _line(out)
    out("Non-clinical, source-grounded evidence review · 2–5 medicines")
    _line(out, "-")
    for label, medicines in EXAMPLES:
        out(f"Example — {label}: {' + '.join(medicines)}")

    # Load the same exact identity and evidence caches used by the web API.
    try:
        service = service or AnalysisServiceV2(DataLayerV2())
    except Exception as exc:
        out(f"Analysis data could not be loaded ({type(exc).__name__}). Check the approved source files.")
        return 2

    count = _read_count(read, out)
    if count is None:
        out("Exiting without an analysis.")
        return 0
    medicines = []
    for index in range(1, count + 1):
        name = read(f"Medicine {index}: ").strip()
        if not name:
            out("Medicine names cannot be empty. Restart and enter all names.")
            return 2
        medicines.append(name)

    # Let the shared validator handle duplicates and malformed medicine names.
    try:
        result = service.analyze({"medicines": medicines})
    except Exception as exc:
        code = getattr(exc, "code", "ANALYSIS_UNAVAILABLE")
        message = getattr(exc, "message", "The request could not be analyzed.")
        out(f"Input or analysis error ({code}): {message}")
        return 2
    _print_result(result, out)
    return 0 if result.get("status") == "success" else 2


if __name__ == "__main__":
    raise SystemExit(run_terminal_demo())
