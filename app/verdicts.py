"""Combine source evidence and rule flags without erasing disagreement or uncertainty."""
from __future__ import annotations

from collections import Counter, defaultdict


SEVERITY_RANK = {"Major": 3, "Moderate": 2, "Minor": 1}


def pair_verdict(pair: dict, mechanism_flags: list[dict]) -> dict:
    """Assign one of six explicit evidence states from Phase 8 fields and v2 rules."""
    identity = pair.get("identity_status", "")
    status = pair.get("ddi_evidence_status", "")
    severity = pair.get("ddinter_severity", "")
    if identity not in ("RESOLVED", "") or status == "IDENTITY_UNRESOLVED":
        verdict = "CANNOT_ASSESS"
    elif status in {"OBSERVED_MAJOR", "OBSERVED_MODERATE", "OBSERVED_MINOR"}:
        verdict = "DOCUMENTED"
    elif status == "OBSERVED_UNKNOWN":
        verdict = "DOCUMENTED_SEVERITY_UNKNOWN"
    elif status == "DRUGBANK_SUPPORTED_ONLY" or pair.get("drugbank_present") == "true":
        verdict = "SOURCE_REPORTED_ONLY"
    elif mechanism_flags:
        verdict = "MECHANISM_FLAGGED"
    else:
        verdict = "NO_RECORD_FOUND"
    sources = []
    if pair.get("ddinter_present") == "true":
        sources.append({"source_id": "DDINTER_PHASE5", "source_record_ids": pair.get("evidence_provenance", ""),
                        "severity": severity or None, "evidence_note": pair.get("ddinter_evidence_note", "")})
    if pair.get("drugbank_present") == "true":
        sources.append({"source_id": "DRUGBANK_PHASE5_INTERACTIONS", "source_record_ids": pair.get("drugbank_interaction_record_ids", ""),
                        "evidence_text": pair.get("drugbank_evidence", ""), "provenance": pair.get("evidence_provenance", "")})
    sources.extend({"source_id": edge.get("source_id", ""), "source_record_id": edge.get("source_record_id", ""),
                    "evidence_level": edge.get("evidence_level", "")} for flag in mechanism_flags for edge in flag.get("mechanism_chain", []))
    unique = {(s.get("source_id", ""), s.get("source_record_id", ""), s.get("evidence_level", "")): s for s in sources}
    summary = {
        "DOCUMENTED": f"DDInter records a {severity.lower()} interaction.",
        "DOCUMENTED_SEVERITY_UNKNOWN": "DDInter records an interaction; severity is not classified.",
        "SOURCE_REPORTED_ONLY": "DrugBank evidence is recorded without a matching DDInter severity classification.",
        "MECHANISM_FLAGGED": "Source-linked mechanism rules flagged a potential relationship; this is not a documented DDI verdict.",
        "NO_RECORD_FOUND": "No matching interaction record was found in the loaded evidence sources; this does not establish absence of risk.",
        "CANNOT_ASSESS": "Identity is unresolved or ambiguous; no pair evidence conclusion was assigned.",
    }[verdict]
    if verdict == "MECHANISM_FLAGGED" and any(flag.get("rule_type") == "SHARED_TARGET" for flag in mechanism_flags):
        summary = "Biological overlap (shared target) - not a documented interaction"
    return {"verdict": verdict, "severity": severity if verdict == "DOCUMENTED" else None,
            "summary": summary, "mechanism_chain": mechanism_flags or None,
            "sources": [unique[key] for key in sorted(unique)],
            "management_note": None}


def regimen_summary(pairs: list[dict], medicine_names: list[str]) -> dict:
    """Summarize evidence classes and deterministic review-priority structure."""
    counts = Counter(pair["verdict"] for pair in pairs)
    severity = max((p.get("severity") for p in pairs if p.get("severity") in SEVERITY_RANK),
                   key=lambda s: SEVERITY_RANK[s], default=None)
    priority = Counter()
    graph = defaultdict(set)
    for pair in pairs:
        if pair["verdict"] not in ("DOCUMENTED", "DOCUMENTED_SEVERITY_UNKNOWN", "SOURCE_REPORTED_ONLY", "MECHANISM_FLAGGED"):
            continue
        a, b = pair.get("pair", ["", ""])
        if a and b:
            priority[a] += 1; priority[b] += 1
            graph[a].add(b); graph[b].add(a)
    priority_drug = sorted(priority, key=lambda n: (-priority[n], n.casefold(), n))[0] if priority else None
    flagged_graph = defaultdict(set)
    for pair in pairs:
        if pair.get("verdict") == "MECHANISM_FLAGGED":
            a, b = pair.get("pair", ["", ""])
            if a and b:
                flagged_graph[a].add(b); flagged_graph[b].add(a)
    clusters = []
    remaining = set(flagged_graph)
    while remaining:
        todo = [min(remaining, key=lambda n: (n.casefold(), n))]
        component = set()
        while todo:
            node = todo.pop()
            if node in component:
                continue
            component.add(node)
            todo.extend(flagged_graph[node] - component)
        remaining -= component
        clusters.append(sorted(component, key=lambda n: (n.casefold(), n)))
    return {"pair_count": len(pairs), "verdict_counts": {key: counts[key] for key in sorted(counts) if counts[key]},
            "highest_observed_severity": severity, "review_priority_drug": priority_drug,
            "review_priority_pair_counts": {k: priority[k] for k in sorted(priority, key=lambda n: (n.casefold(), n))},
            "mechanism_flagged_clusters": sorted(clusters, key=lambda c: (len(c), c))}
