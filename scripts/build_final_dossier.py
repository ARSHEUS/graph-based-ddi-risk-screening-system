"""Build the final repository-backed GBDIRSS audit reports and technical dossier."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.build_phase_filename_map import build_rows as build_phase_filename_rows

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    BaseDocTemplate, PageTemplate, Frame, Paragraph, Spacer, PageBreak, Table,
    TableStyle, KeepTogether, Preformatted, Image, Flowable, NextPageTemplate,
)
from reportlab.platypus.tableofcontents import TableOfContents
from reportlab.graphics.shapes import Drawing, String, Rect, Line, Circle, Polygon
from reportlab.graphics.charts.barcharts import VerticalBarChart

DATA = ROOT / "datasets"
OUT = ROOT / "output" / "pdf" / "GBDIRSS_Final_Technical_Research_Dossier.pdf"
REPORTS = ROOT / "reports"
TODAY = date.today().isoformat()


def read_rows(path: str, headerless: bool = False, names: list[str] | None = None):
    """Read small/report tables while preserving field text exactly as stored."""
    with (ROOT / path).open("r", encoding="utf-8-sig", newline="") as stream:
        if headerless:
            return list(csv.DictReader(stream, fieldnames=names))
        return list(csv.DictReader(stream))


def stream_rows(path: Path):
    """Yield CSV records without materializing the large Phase 7 artifact."""
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def sha256(path: Path) -> str:
    """Hash a file incrementally so large datasets need little extra memory."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def csv_write(path: Path, rows: list[dict], fields: list[str] | None = None):
    """Write deterministic UTF-8 reports with stable field and line ordering."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if fields is None:
        fields = list(rows[0]) if rows else []
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def file_stats(path: Path):
    """Count CSV rows and preserve the first four literal data rows for appendices."""
    samples = []
    count = 0
    fields = []
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames or []
        for row in reader:
            count += 1
            if len(samples) < 4:
                samples.append(row)
    return count, fields, samples


def truncate(value, limit=90):
    """Keep source-derived cells readable and mark any display-only truncation."""
    text = "" if value is None else str(value)
    if len(text) <= limit:
        return text
    return text[: limit - 18] + " [display shortened]"


def esc(value):
    """Escape arbitrary repository text before placing it in a PDF paragraph."""
    text = str(value if value is not None else "")
    # Replace glyphs missing from the built-in PDF fonts with clear ASCII equivalents.
    text = text.translate(str.maketrans({
        "–": "-", "—": "-", "−": "-", "→": "->", "≈": "about ", "≠": "!=",
        "∩": " intersect ", "∪": " union ", "•": " | ", "×": " x ",
        "≤": "<=", "≥": ">=", "²": "^2", "’": "'", "“": '"', "”": '"',
    }))
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def row_count(path: str):
    return file_stats(ROOT / path)[0]


def build_live_examples():
    """Run fixed repository examples through the supported service for the appendix."""
    sys.path.insert(0, str(ROOT))
    from app.analysis_service import AnalysisServiceV2
    from app.data_layer import DataLayerV2
    from terminal_demo import _print_result

    started = time.perf_counter()
    service = AnalysisServiceV2(DataLayerV2())
    service.startup_seconds = time.perf_counter() - started
    cases = [
        ("Major interaction with mechanism chain", ["Nortriptyline", "Vemurafenib"]),
        ("Unknown severity", ["Abacavir", "Lactulose"]),
        ("No record in loaded sources", ["Metformin", "Midazolam"]),
        ("Biological target overlap", ["Antihemophilic factor, human recombinant", "Ascorbic acid"]),
        ("Unresolved identity", ["Tofacitinib", "Unrecognized test name"]),
    ]
    output = []
    results = {}
    for title, medicines in cases:
        result = service.analyze({"medicines": medicines})
        lines = []
        _print_result(result, lines.append)
        output.append((title, medicines, "\n".join(lines)))
        results[tuple(medicines)] = result
    return service.startup_seconds, output, results


def gather_inventory():
    """Inventory repository files and mark their role, status, and reproducibility use."""
    ignored = {".git", ".venv", "venv", "node_modules", "__pycache__"}
    rows = []
    for path in sorted(ROOT.rglob("*")):
        rel = path.relative_to(ROOT)
        if any(part in ignored for part in rel.parts) or not path.is_file():
            continue
        if rel.parts[:3] == ("output", "pdf", "rendered"):
            continue
        try:
            size = path.stat().st_size
            digest = sha256(path)
        except OSError:
            size, digest = -1, "UNREADABLE"
        parts = rel.parts
        if parts[0] == "datasets":
            category = "frozen scientific data/artifact"
            state = "protected Phase 1–9 output or source; retain"
        elif parts[0] == "phase10":
            category = "system integration / test / report"
            state = "active Phase 10 adapter or validation artifact"
        elif parts[0] == "backend":
            category = "legacy exploratory backend"
            state = "historical, not used by Phase 10"
        elif parts[0] == "data":
            category = "legacy curated input"
            state = "retained for historical backend reproducibility"
        elif path.suffix.lower() == ".py":
            category = "source code"
            state = "active or historical; see code-quality appendix"
        elif path.suffix.lower() in {".md", ".txt"}:
            category = "documentation / report"
            state = "retain for reproducibility or orientation"
        else:
            category = "configuration / generated artifact / other"
            state = "retain unless separately marked removable"
        rows.append({
            "path": rel.as_posix(), "category": category, "bytes": size,
            "sha256": digest, "empty": str(size == 0).lower(), "disposition": state,
        })
    return rows


def count_ddinter():
    """Recompute the raw DDInter observations and unordered pair counts."""
    paths = sorted((DATA / "ddinter2.0").glob("*.csv"))
    rows = 0
    ids, names = set(), set()
    pairs = Counter()
    pair_files = defaultdict(set)
    exact = Counter()
    directed = Counter()
    severity = Counter()
    self_pairs = 0
    for path in paths:
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            for row in reader:
                rows += 1
                a, b = row["DDInterID_A"], row["DDInterID_B"]
                ids.update((a, b)); names.update((row["Drug_A"], row["Drug_B"]))
                key = tuple(sorted((a, b)))
                pairs[key] += 1
                directed[(a, b)] += 1
                pair_files[key].add(path.name)
                exact[tuple(row.get(k, "") for k in ("DDInterID_A", "Drug_A", "DDInterID_B", "Drug_B", "Level"))] += 1
                severity[row["Level"]] += 1
                self_pairs += int(a == b)
    reciprocal = sum(1 for a, b in directed if a < b and directed.get((b, a), 0) > 0)
    return {
        "files": len(paths), "rows": rows, "drug_ids": len(ids), "drug_names": len(names),
        "unordered_pairs": len(pairs), "exact_duplicate_rows": sum(v - 1 for v in exact.values()),
        "pairs_multiple_files": sum(len(v) > 1 for v in pair_files.values()),
        "reciprocal_groups": reciprocal, "self_pairs": self_pairs, "severity": severity,
        "pair_counts": pairs,
    }


def make_styles():
    """Create compact academic report styles with consistent color and spacing."""
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="CoverTitle", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=28, leading=34, textColor=colors.HexColor("#14324A"), alignment=TA_CENTER, spaceAfter=12))
    styles.add(ParagraphStyle(name="CoverSub", parent=styles["Normal"], fontName="Helvetica", fontSize=14, leading=20, textColor=colors.HexColor("#315C78"), alignment=TA_CENTER, spaceAfter=12))
    styles.add(ParagraphStyle(name="H1x", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=17, leading=21, textColor=colors.HexColor("#14324A"), spaceBefore=8, spaceAfter=10, keepWithNext=True))
    styles.add(ParagraphStyle(name="H2x", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=colors.HexColor("#25617C"), spaceBefore=10, spaceAfter=5, keepWithNext=True))
    styles.add(ParagraphStyle(name="Bodyx", parent=styles["BodyText"], fontName="Helvetica", fontSize=8.6, leading=12, spaceAfter=6))
    styles.add(ParagraphStyle(name="Smallx", parent=styles["BodyText"], fontName="Helvetica", fontSize=7, leading=9, spaceAfter=3))
    styles.add(ParagraphStyle(name="Tinyx", parent=styles["BodyText"], fontName="Helvetica", fontSize=6.2, leading=7.7, wordWrap="CJK"))
    styles.add(ParagraphStyle(name="Calloutx", parent=styles["BodyText"], fontName="Helvetica-Bold", fontSize=9, leading=13, textColor=colors.HexColor("#14324A"), backColor=colors.HexColor("#E8F2F6"), borderColor=colors.HexColor("#8BB8C8"), borderWidth=0.7, borderPadding=8, spaceBefore=5, spaceAfter=9))
    styles.add(ParagraphStyle(name="TOCx", parent=styles["BodyText"], fontName="Helvetica", fontSize=9, leading=12, leftIndent=12))
    return styles


class DossierDocTemplate(BaseDocTemplate):
    """Add running page furniture and collect headings for the table of contents."""
    def __init__(self, filename, **kwargs):
        super().__init__(filename, **kwargs)
        frame = Frame(18 * mm, 17 * mm, A4[0] - 36 * mm, A4[1] - 34 * mm, id="normal", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
        self.addPageTemplates(PageTemplate(id="main", frames=frame, onPage=self._page))

    def _page(self, canvas, doc):
        if doc.page == 1:
            return
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#BCD0D9"))
        canvas.line(18 * mm, 13 * mm, A4[0] - 18 * mm, 13 * mm)
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#496777"))
        canvas.drawString(18 * mm, 9 * mm, "GBDIRSS | Final Technical & Research Dossier | Repository-derived snapshot")
        canvas.drawRightString(A4[0] - 18 * mm, 9 * mm, f"{doc.page}")
        canvas.restoreState()

    def afterFlowable(self, flowable):
        if isinstance(flowable, Paragraph) and flowable.style.name in {"H1x", "H2x"}:
            level = 0 if flowable.style.name == "H1x" else 1
            text = flowable.getPlainText()
            key = f"toc-{self.page}-{len(text)}-{level}"
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(text, key, level=level, closed=False)
            self.notify("TOCEntry", (level, text, self.page, key))


def make_table(rows, widths=None, header=True, font=7.2, repeat=1, align="LEFT"):
    """Render data tables with repeatable headers and wrapped source excerpts."""
    wrapped = []
    for ridx, row in enumerate(rows):
        wrapped.append([Paragraph(esc(cell), ParagraphStyle(f"t{ridx}-{cidx}", fontName="Helvetica-Bold" if header and ridx == 0 else "Helvetica", fontSize=font, leading=font + 1.4, wordWrap="CJK")) for cidx, cell in enumerate(row)])
    table = Table(wrapped, colWidths=widths, repeatRows=repeat if header else 0, hAlign=align, splitByRow=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DCEAF0")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#14324A")),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#B9CBD2")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    for r in range(1, len(rows)):
        if r % 2 == 0:
            style.append(("BACKGROUND", (0, r), (-1, r), colors.HexColor("#F5F8FA")))
    table.setStyle(TableStyle(style))
    return table


def flow_text(story, styles, text, style="Bodyx"):
    story.append(Paragraph(text, styles[style]))


def heading(story, styles, title, level=1):
    story.append(Paragraph(esc(title), styles["H1x" if level == 1 else "H2x"]))


def callout(story, styles, text):
    story.append(Paragraph(text, styles["Calloutx"]))


def section(story, styles, title, paragraphs=()):
    heading(story, styles, title)
    for paragraph in paragraphs:
        flow_text(story, styles, paragraph)


def architecture_drawing():
    """Draw the documented source-to-user architecture and its separated evidence streams."""
    d = Drawing(500, 320)
    nodes = [
        (185, 286, "Raw sources: DDInter / DrugBank / RxNorm"),
        (185, 248, "Validation + source-scoped identity candidates"),
        (185, 210, "Phase 4.1 exact authoritative resolution"),
        (185, 172, "Phase 5 provenance-preserving evidence"),
        (185, 134, "Phase 6 edge-removed topology features"),
        (185, 96, "Phase 7 benchmark (not clinical risk)"),
        (185, 58, "Phase 8 regimen + Phase 9 deterministic XAI"),
        (185, 20, "Phase 10 API / terminal response"),
    ]
    for x, y, label in nodes:
        d.add(Rect(x, y, 240, 25, rx=5, ry=5, fillColor=colors.HexColor("#E8F2F6"), strokeColor=colors.HexColor("#5D91A5")))
        d.add(String(x + 8, y + 8, label, fontSize=7.2, fillColor=colors.HexColor("#14324A")))
    for i in range(len(nodes) - 1):
        x, y, _ = nodes[i]
        d.add(Line(x + 120, y, x + 120, y - 11, strokeColor=colors.HexColor("#42788D"), strokeWidth=1))
        d.add(Polygon([x + 116, y - 10, x + 124, y - 10, x + 120, y - 15], fillColor=colors.HexColor("#42788D"), strokeColor=None))
    # Side notes distinguish evidence types and make missingness explicit.
    d.add(String(8, 274, "DDInter: pair + severity", fontSize=7, fillColor=colors.HexColor("#376B55")))
    d.add(String(8, 260, "DrugBank: DDI text + targets", fontSize=7, fillColor=colors.HexColor("#376B55")))
    d.add(String(8, 246, "RxNorm: terminology only", fontSize=7, fillColor=colors.HexColor("#376B55")))
    d.add(String(8, 170, "Unresolved stays unresolved", fontSize=7, fillColor=colors.HexColor("#9A552F")))
    d.add(String(8, 155, "Missing evidence is not negative", fontSize=7, fillColor=colors.HexColor("#9A552F")))
    d.add(String(8, 90, "Model score is a ranking signal", fontSize=7, fillColor=colors.HexColor("#9A552F")))
    d.add(String(8, 74, "XAI is post-hoc biological context", fontSize=7, fillColor=colors.HexColor("#9A552F")))
    return d


def workflow_drawing():
    """Draw the current input-to-report stages with bounded regimen size."""
    labels = ["Input 2–5", "Validate", "Resolve exact", "Generate n(n−1)/2", "Evidence + model support", "Regimen + XAI", "Report + warnings"]
    d = Drawing(500, 95)
    x0, w, gap, y = 5, 62, 9, 35
    for i, label in enumerate(labels):
        x = x0 + i * (w + gap)
        d.add(Rect(x, y, w, 38, rx=4, ry=4, fillColor=colors.HexColor("#E8F2F6"), strokeColor=colors.HexColor("#5D91A5")))
        lines = label.split(" ")
        text = label
        d.add(String(x + 4, y + 15, text[:32], fontSize=6.1, fillColor=colors.HexColor("#14324A")))
        if i < len(labels) - 1:
            d.add(Line(x + w, y + 19, x + w + gap - 2, y + 19, strokeColor=colors.HexColor("#42788D"), strokeWidth=1.1))
            d.add(Polygon([x + w + gap - 6, y + 22, x + w + gap - 1, y + 19, x + w + gap - 6, y + 16], fillColor=colors.HexColor("#42788D"), strokeColor=None))
    d.add(String(2, 12, "Unresolved inputs remain visible | duplicates do not create artificial pairs | no evidence is not safety", fontSize=7, fillColor=colors.HexColor("#6A492E")))
    return d


def conceptual_tree_drawing():
    """Show a conceptual, non-fitted tree without invented model thresholds."""
    d = Drawing(460, 220)
    d.add(String(6, 206, "Conceptual Decision Tree - explanatory illustration, not the exact trained tree", fontSize=9, fillColor=colors.HexColor("#9A552F")))
    nodes = [(172, 166, 120, 26, "Both endpoints in training graph?"), (34, 105, 132, 32, "No: topology unavailable\nscore remains unavailable"), (282, 105, 132, 32, "Yes: degree, Jaccard, path\nenter benchmark features"), (282, 42, 132, 32, "Model emits ranking signal\n(not clinical probability)")]
    for x, y, w, h, label in nodes:
        d.add(Rect(x, y, w, h, rx=5, ry=5, fillColor=colors.HexColor("#F1F6F8"), strokeColor=colors.HexColor("#5D91A5")))
        for i, line in enumerate(label.split("\n")):
            d.add(String(x + 5, y + h / 2 - 3 - i * 9, line, fontSize=7, fillColor=colors.HexColor("#14324A")))
    d.add(Line(232, 166, 100, 137, strokeColor=colors.HexColor("#42788D")))
    d.add(Line(232, 166, 348, 137, strokeColor=colors.HexColor("#42788D")))
    d.add(Line(348, 105, 348, 74, strokeColor=colors.HexColor("#42788D")))
    d.add(String(148, 146, "No", fontSize=7)); d.add(String(286, 146, "Yes", fontSize=7))
    return d


def actual_graph_drawing(ddi_rows, entity_names=None):
    """Draw a small real edge-induced subgraph selected from the Phase 5 canonical table."""
    adj = defaultdict(set)
    labels = dict(entity_names or {})
    edge_set = set()
    for row in ddi_rows:
        a, b = row.get("canonical_drug_a", ""), row.get("canonical_drug_b", "")
        if not a or not b or a == b:
            continue
        na = row.get("ddinter_name_a", row.get("drug_a_name", a))
        nb = row.get("ddinter_name_b", row.get("drug_b_name", b))
        labels.setdefault(a, na); labels.setdefault(b, nb)
        adj[a].add(b); adj[b].add(a)
        edge_set.add(tuple(sorted((a, b))))
    hub = max(adj, key=lambda drug: (len(adj[drug]), drug))
    neighbors = sorted(adj[hub])[:4]
    chosen = [hub] + neighbors
    keep = set(chosen)
    edges = [(a, b) for a, b in sorted(edge_set) if a in keep and b in keep]
    coords = {hub: (235, 140)}
    positions = [(90, 205), (380, 205), (90, 55), (380, 55)]
    for drug, xy in zip(neighbors, positions):
        coords[drug] = xy
    d = Drawing(500, 260)
    d.add(String(8, 244, "Actual repository-derived subgraph | canonical Phase 5 DDInter pair records", fontSize=8, fillColor=colors.HexColor("#376B55")))
    for a, b in edges:
        xa, ya = coords[a]; xb, yb = coords[b]
        d.add(Line(xa, ya, xb, yb, strokeColor=colors.HexColor("#5D91A5"), strokeWidth=1.3))
    for drug, (x, y) in coords.items():
        d.add(Circle(x, y, 21, fillColor=colors.HexColor("#E8F2F6"), strokeColor=colors.HexColor("#25617C"), strokeWidth=1.2))
        name = labels.get(drug, drug)
        d.add(String(x - 36, y - 31, truncate(name, 16), fontSize=6.5, fillColor=colors.HexColor("#14324A")))
    d.add(String(8, 14, f"Selected hub: {truncate(labels.get(hub, hub), 35)} | shown edges: {len(edges)} | figure is a sample, not the full model graph", fontSize=7, fillColor=colors.HexColor("#496777")))
    return d


def bar_chart(models):
    """Plot actual pair-holdout average-precision means from Phase 7 result rows."""
    selected = [r for r in models if r.get("split_strategy") == "PAIR_HOLDOUT" and r.get("metric") == "average_precision"]
    order = ["Majority", "LogisticRegression", "DecisionTree", "RandomForest", "HistGradientBoosting"]
    vals = []
    for model in order:
        row = next((r for r in selected if r.get("model") == model), None)
        vals.append(float(row["mean"]) if row else 0.0)
    d = Drawing(450, 220)
    chart = VerticalBarChart()
    chart.x = 48; chart.y = 30; chart.height = 160; chart.width = 370
    chart.data = [vals]
    chart.categoryAxis.categoryNames = ["Majority", "Logistic", "Tree", "Forest", "HistGB"]
    chart.categoryAxis.labels.fontName = "Helvetica"
    chart.categoryAxis.labels.fontSize = 7
    chart.valueAxis.valueMin = 0
    chart.valueAxis.valueMax = 1
    chart.valueAxis.valueStep = .2
    chart.valueAxis.labels.fontSize = 7
    chart.bars[0].fillColor = colors.HexColor("#3A8195")
    chart.barWidth = 32
    chart.groupSpacing = 22
    d.add(chart)
    d.add(String(60, 200, "Pair-holdout average precision (actual Phase 7 aggregate means)", fontSize=8, fillColor=colors.HexColor("#14324A")))
    return d


def cleanup_entries():
    """Return the reviewed cleanup decisions used by both reports and PDF."""
    return [
        {"path": "docker-compose.yml", "action": "removed", "reason": "zero-byte placeholder; no runtime, build, documentation, or test references found"},
        {"path": "frontend/package.json", "action": "removed", "reason": "zero-byte placeholder; no active frontend manifest or Phase 10 dependency"},
        {"path": "frontend/node_modules/", "action": "removed", "reason": "generated dependency cache with no active frontend manifest or Phase 10 use"},
        {"path": "backend/venv/", "action": "removed", "reason": "obsolete nested environment for the legacy prototype; the root .venv was intentionally retained"},
        {"path": "rebuild.ps1", "action": "retained and marked historical", "reason": "preserves project provenance; contains reset --hard, clean -fd and force-push commands; explicitly marked do-not-execute; final-pass deletion blocked before execution"},
        {"path": "paper_model.py", "action": "retained and documented", "reason": "historical model experiment; requires separate external SQLite data and may install packages; excluded from validated pipeline; final-pass deletion blocked before execution"},
        {"path": "tmp/ and output/pdf/rendered/", "action": "not removed", "reason": "final-pass removal blocked before execution by automatic approval reviewer usage limit; no alternate deletion path used"},
        {"path": "backend/app/*.py", "action": "retained and documented", "reason": "legacy prototype with different labels, training, and /screen API; kept as provenance, excluded from Phase 10"},
        {"path": "datasets/modeling/phase7_test_predictions.csv", "action": "retained", "reason": "runtime lookup used by Phase 8/10; approximately 195 MB; required to preserve persisted prediction availability"},
        {"path": "datasets/**/__pycache__/", "action": "removed where deletion was permitted", "reason": "regenerable Python bytecode cache; ignored in .gitignore"},
    ]


def build_reports(ddstats, inventory, test_rows, startup, pdf_size=None):
    """Write machine-readable inventory, cleanup log, scorecard, and audit summaries."""
    csv_write(REPORTS / "final_repository_audit.csv", inventory)
    cleanup = cleanup_entries()
    csv_write(REPORTS / "final_cleanup_log.csv", cleanup)
    mapping = build_phase_filename_rows()
    csv_write(REPORTS / "final_filename_mapping.csv", mapping)
    scorecard = [
        ("Data engineering", 7.5, "Multi-stage raw-to-canonical artifacts and audits exist; source version/licensing metadata is not uniformly encoded."),
        ("Identity resolution", 8.0, "Reviewed exact mappings and explicit unresolved closure; 11 identities remain unresolved and RxNorm extract is small."),
        ("Evidence integration", 7.5, "Source and severity semantics preserved; coverage and provenance remain bounded by source data."),
        ("Graph methodology", 6.5, "Symmetric topology features with edge removal; topology is sparse for unseen drugs."),
        ("ML methodology", 6.0, "Classical CPU baselines and reproducible splits; sampled absences are unlabeled, not true negatives."),
        ("Leakage control", 8.0, "Target-edge and feature isolation checks are recorded and passed."),
        ("Evaluation quality", 8.0, "Pair and drug-disjoint protocols, seeds, AP, AUROC, calibration, ablations, and bootstrap reported."),
        ("Regimen analysis", 7.5, "Two-to-five medicine aggregation with evidence coverage and graph structure; not patient-specific."),
        ("Mechanistic XAI", 6.5, "Deterministic and traceable to selected evidence; sparse and post-hoc, not model-internal."),
        ("API/system engineering", 7.5, "Standard-library service, read-only cache, bounded validation, deterministic output; socket test may be blocked by host policy."),
        ("Reproducibility", 8.0, "Build manifests, hashes, frozen regressions, and reports; runtime environment and source snapshots need ongoing maintenance."),
        ("Code quality", 6.5, "Core pipeline is modular and documented; legacy prototype and some compressed Phase 10 formatting remain."),
        ("Documentation", 8.0, "Repository-backed dossier and run instructions; final scores do not imply publication readiness."),
        ("Research contribution", 5.5, "Credible integration/evaluation contribution; individual methods are established and novelty is mainly workflow discipline."),
        ("Clinical readiness", 0.5, "No clinical calibration, prospective validation, expert outcomes review, or clinical deployment evidence."),
    ]
    csv_write(REPORTS / "final_scorecard.csv", [{"dimension": n, "score_out_of_10": f"{s:.1f}", "evidence_and_caveat": e} for n, s, e in scorecard])
    unresolved = read_rows("datasets/audit/final_identity_unresolved.csv")
    closure = {r["metric"]: int(r["count"]) for r in read_rows("datasets/audit/final_identity_coverage.csv") if r.get("metric")}
    candidates = closure.get("total_candidates", 1540)
    confirmed_count = closure.get("final_confirmed", candidates - len(unresolved))
    tests_total = sum(1 for r in test_rows if r.get("status") in {"PASS", "SKIP", "FAIL"})
    passed_line = next((r.get("details", "") for r in test_rows if "suites" in r.get("test_id", "")), "Test summary unavailable")
    validation = f"""# Final validation snapshot\n\nDate: {TODAY}\n\n- Phase 10 test summary: {passed_line}. Test summary records: {tests_total}.\n- Phase 1–9 scientific outputs: protected and not edited by this dossier build.\n- Data loading: measured by Phase 10 at startup; this dossier build also instantiates the same service to capture actual example outputs (startup observed here: {startup:.3f} s).\n- DDInter: {ddstats['rows']:,} raw observations across {ddstats['files']} source CSVs, {ddstats['unordered_pairs']:,} unordered ID-pair groups, {ddstats['exact_duplicate_rows']:,} exact duplicate observations.\n- Final project maturity: research/engineering prototype, not clinically validated.\n- Final project judgment: READY TO FREEZE WITH DOCUMENTED LIMITATIONS, conditional on the reported regression suite and the documented loopback limitation if the host blocks sockets.\n\nThis report is generated from current repository artifacts. It makes no clinical safety or treatment claim.\n"""
    (REPORTS / "final_validation_report.md").write_text(validation, encoding="utf-8")
    code_rows = []
    for row in inventory:
        if row["path"].endswith(".py"):
            code_rows.append(f"| `{row['path']}` | {row['category']} | {row['disposition']} |")
    code_report = """# Final code-quality and source disposition\n\n## Active validated runtime\n\nThe v2 website and terminal demo use one modular service: `validation.py` validates request shape; `data_layer_v2.py` loads the bounded read-only identity, evidence, and mechanism tables; `analysis_service_v2.py` coordinates exact identity, frozen Phase 8 pair generation, source-backed mechanism flags, and v2 verdicts; `api_v2.py` serves bounded JSON requests and static assets. Phase 6/7 prediction tables are not loaded by this interface. The original `run_api.py` remains only for comparison against the earlier model-enabled adapter and regression tests.\n\n## Frozen scientific sources\n\nPhase 1–9 builders and outputs remain unchanged; Phase 8/9 paths are used as stable references and regression baselines. The v2 R1–R5 adapter adds source-traceable flags without rewriting those calculations. Phase 7's drug-disjoint result remains weak and is disclosed.\n\n## Legacy or historical code\n\nThe separate `backend/app` prototype uses separate data, training, semantics, and a `/screen` route; it is not part of the supported v2 workflow. `paper_model.py` is an external-data experiment and is not run. `rebuild.ps1` is historical and must not be executed because it contains destructive Git commands.\n\n## Complete Python source inventory\n\n| Path | Role | Disposition |\n|---|---|---|\n""" + "\n".join(code_rows) + "\n"
    (REPORTS / "final_code_quality_report.md").write_text(code_report, encoding="utf-8")
    audit = """# Final repository audit\n\nAudit scans repository files excluding `.git`, Python virtual environments, `node_modules`, bytecode caches and rendered QA previews. SHA-256 digests are recorded in `final_repository_audit.csv`; that CSV's own self-referential digest is omitted. Phase 1–9 data/build outputs were preserved. File-level content is represented by the repository itself plus actual sample appendices in the PDF.\n\n## Safe cleanup decisions\n\n""" + "\n".join(f"- `{r['path']}` — {r['action']}: {r['reason']}." for r in cleanup) + "\n\n## Identity and data checks\n\n" + f"- Identity closure: {candidates:,} reviewed candidate mappings; {confirmed_count:,} confirmed ({confirmed_count/candidates*100:.4f}%); {len(unresolved)} unresolved; no candidate was guessed.\n- DDInter raw observations: {ddstats['rows']:,}; canonical unordered pair groups: {ddstats['unordered_pairs']:,}; exact duplicate rows: {ddstats['exact_duplicate_rows']:,}.\n- The known large prediction artifact stays because the runtime reads it. No identical SHA-256 duplicate files were found in the earlier forensic scan of tracked/source scopes.\n\n"
    (REPORTS / "final_repository_audit.md").write_text(audit, encoding="utf-8")


def build_pdf(ddstats, inventory, test_rows, startup, examples, results):
    """Assemble the full dossier from real repository records and outputs."""
    cleanup = cleanup_entries()
    styles = make_styles()
    story = []
    # Cover page identifies the research scope and the repository snapshot date.
    story += [Spacer(1, 35 * mm), Paragraph("GBDIRSS", styles["CoverTitle"]),
              Paragraph("Graph-Based Drug Interaction Risk Screening System", styles["CoverSub"]),
              Spacer(1, 10 * mm),
              Paragraph("A Provenance-Aware, Leakage-Controlled Graph-Based Framework for Drug–Drug Interaction Analysis and Regimen-Level Risk Assessment", styles["CoverSub"]),
              Spacer(1, 20 * mm),
              Paragraph("Healthcare Bioinformatics • Major Project<br/>Technical &amp; Research Dossier<br/>Final Frozen Version", styles["CoverSub"]),
              Spacer(1, 16 * mm),
              Paragraph(f"Repository-backed snapshot • {TODAY}<br/>Python • CPU-oriented implementation", styles["Bodyx"]),
              Spacer(1, 12 * mm),
              Paragraph("Research prototype only • Not clinically validated • Not a medical decision tool", styles["Calloutx"]), PageBreak()]

    # Contents are populated from numbered headings after pagination.
    heading(story, styles, "Contents")
    toc = TableOfContents()
    toc.levelStyles = [styles["TOCx"], ParagraphStyle("toc2", parent=styles["TOCx"], fontSize=8, leftIndent=26, leading=10)]
    story.append(toc)
    story.append(PageBreak())

    heading(story, styles, "1. Executive summary")
    heading(story, styles, "In plain language", 2)
    flow_text(story, styles, "People often take several medicines at once, so checking every possible pair can be useful. GBDIRSS helps organize that task by resolving names where evidence permits, collecting recorded interaction evidence, measuring a limited drug-network structure, and summarizing the whole two-to-five-medicine regimen. It keeps unknown or missing information visible. It does not decide whether a regimen is safe, predict a particular patient's harm, or replace a pharmacist or clinician.")
    heading(story, styles, "Technical summary", 2)
    flow_text(story, styles, "The repository implements a staged pipeline: source audits and identity crosswalks; Phase 5 provenance-preserving DDInter/DrugBank integration; Phase 6 leakage-controlled undirected graph construction and degree/Jaccard/shortest-path features; Phase 7 CPU model benchmarks; Phase 8 pairwise evidence and regimen aggregation; Phase 9 deterministic post-hoc target/mechanism evidence; and Phase 10 API/terminal adapters. The scientific contribution is the reproducible, uncertainty-aware integration and evaluation workflow. The component methods are established rather than claimed as new algorithms.")
    callout(story, styles, "Non-biased headline: pair-holdout average precision is high relative to prevalence, but the drug-disjoint experiment is at prevalence-level AP with AUROC ≈ 0.5 and no test pair has both endpoints represented in the training graph. The model did not demonstrate meaningful unseen-drug generalization.")
    story.append(make_table([["Question", "Repository-backed answer", "Limit"],
        ["What problem?", "Organize DDI evidence and topology for small regimens.", "Not a clinical decision or harm prediction system."],
        ["Why identity?", "Names and products can map ambiguously; exact reviewed mappings reduce unsafe joins.", "11 candidate mappings remain unresolved; RxNorm extract is tiny."],
        ["Why graph?", "Pair links induce topology features and regimen network summaries.", "Topology disappears for unseen nodes under current features."],
        ["Why leakage controls?", "Prevent the target pair or protected evidence from leaking into test features.", "Valid evaluation remains bounded by sampled controls and source coverage."],
        ["What does XAI add?", "Traceable mechanism/target records as post-hoc context.", "Does not explain model internals or establish causality."],
    ], widths=[34*mm, 78*mm, 62*mm], font=7.1))

    heading(story, styles, "2. Problem definition, motivation, and objectives")
    flow_text(story, styles, "Polypharmacy, including among older adults, creates combinations whose pair count grows quadratically. For n medicines, there are n(n−1)/2 unique unordered pairs: 2→1, 3→3, 4→6, and 5→10. Pair count alone does not account for evidence quality, severity, network structure, identity uncertainty, or missing information. A recorded interaction can be represented under differing names or identifiers; source coverage is incomplete; and graph models can look strong when drug identities or edges cross evaluation boundaries.")
    flow_text(story, styles, "The engineering problem is to produce a deterministic, provenance-aware summary for a small user-provided regimen while keeping observed evidence, model support, mechanistic context, and unknown states separate.")
    story.append(make_table([["Implemented objective", "Evidence in repository"],
        ["Resolve identities conservatively", "Phase 4.1 frozen crosswalk; exact normalization; unresolved closure."],
        ["Preserve evidence provenance", "Phase 5 canonical/evidence/raw-record map outputs."],
        ["Test topology fairly", "Phase 6 target-edge removal; Phase 7 pair and drug-disjoint protocols."],
        ["Support regimen summaries", "Phase 8 pair generation, severity/evidence aggregates and network metrics."],
        ["Provide deterministic explanation context", "Phase 9 target/mechanism rule outputs."],
        ["Expose a bounded interface", "Phase 10 2–5 validation, JSON API, terminal demo and frozen-output assertions."],
    ], widths=[55*mm, 119*mm], font=7.2))
    heading(story, styles, "Research questions and findings", 2)
    story.append(make_table([["Question", "Finding", "Interpretation / limitation"],
        ["Can heterogeneous evidence be integrated without losing provenance?", "Yes, in the canonical tables and evidence view.", "Identifier coverage and source quality remain bounded."],
        ["Does topology carry useful pair-holdout signal?", "AP≈0.979 vs prevalence≈0.889 under the declared split.", "Observed-vs-unobserved task; not universal DDI truth."],
        ["How does drug-disjoint evaluation change the story?", "AP≈0.8816, near prevalence; AUROC≈0.5.", "No meaningful unseen-drug generalization demonstrated."],
        ["Does regimen analysis add information beyond pair checks?", "Counts, coverage, network concentration, components and clusters are summarized.", "No validated patient-specific combined-risk function."],
        ["Can biology add deterministic explanations?", "Phase 9 reports selected target/mechanism relations.", "Sparse context; not causality and not the model's internal rationale."],
        ["What happens on missing identity/evidence?", "Unresolved names and no-record states remain explicit.", "Coverage gaps persist; missing is not negative."],
    ], widths=[48*mm, 61*mm, 65*mm], font=6.7))

    heading(story, styles, "3. Architecture and end-to-end workflow")
    flow_text(story, styles, "The pipeline keeps identity evidence separate from interaction labels; DrugBank targets separate from DDInter severity; model ranking support separate from recorded evidence; and Phase 9 post-hoc XAI separate from Phase 7 model internals.")
    story.append(architecture_drawing())
    story.append(Spacer(1, 4*mm))
    story.append(workflow_drawing())
    flow_text(story, styles, "At runtime, JSON shape and 2–5 limits are checked first. Phase 8 resolves exact names using the frozen identity layer, records unresolved and duplicate canonical identities, generates all unique pairs, and looks up source evidence and persisted model support. Phase 9 explanations are attached from frozen outputs/rules. The response preserves uncertainty and stable ordering.")
    story.append(make_table([["Stage", "Input", "Processing", "Output / purpose"],
        ["Validation", "JSON object with medicine strings", "Shape, type, count, whitespace and exact-duplicate checks", "Stable validation code before lookup."],
        ["Identity", "Original names", "Phase 4.1 exact resolution; no fuzzy correction", "Resolved, unresolved, canonical duplicates."],
        ["Pair/evidence", "Effective resolved identities", "Phase 8 pair generation and Phase 5 evidence joins", "One row per unordered pair with source status."],
        ["Model support", "Pair + topology availability", "Lookup persisted Phase 7 predictions only when valid", "Ranking signal or unavailable; never zero-imputed."],
        ["Regimen", "Pair results", "Phase 8 aggregate counts/density/coverage/network", "Regimen profile without summing model scores."],
        ["Mechanism/XAI", "Pair evidence + target/mechanism data", "Phase 9 deterministic relation rules", "Traceable biological context and evidence level."],
        ["Response", "All prior outputs", "Format stable JSON and human-readable categories", "Warnings, limitations and provenance."],
    ], widths=[27*mm, 34*mm, 66*mm, 47*mm], font=6.4))

    heading(story, styles, "4. Data sources, schemas, quality, and identity")
    flow_text(story, styles, "All displayed samples below are representative rows from files present in this repository, not synthetic examples. Long text cells are visibly shortened only for page layout. Raw row counts are observations, not unique clinical interactions.")
    story.append(make_table([["Dataset", "Repository role", "Observed size / key caveat"],
        ["DDInter 2.0", "Primary recorded pair/severity evidence.", f"{ddstats['rows']:,} raw observations, {ddstats['unordered_pairs']:,} unordered ID pairs; repeated observations exist."],
        ["DrugBank-derived", "Interaction descriptions, targets and mechanism context.", "54,027 interaction rows; no severity column; only 196/3,817 endpoint IDs have metadata."],
        ["RxNorm", "Terminology/identity evidence.", "18 RxCUIs and 28 strings in supplied extract; not a complete RxNorm reference."],
        ["Phase 6/7", "Topology examples, split labels and results.", "Unobserved controls are not verified negatives; Phase 7 predictions file ≈195 MB."],
        ["Phase 8/9", "Regimen and mechanistic outputs.", "Frozen output tables plus engines; mechanism availability is sparse."],
    ], widths=[34*mm, 64*mm, 76*mm], font=7))

    dd_sev = ddstats["severity"]
    heading(story, styles, "DDInter data quality", 2)
    flow_text(story, styles, f"Recomputed across {ddstats['files']} source CSVs: {ddstats['rows']:,} raw rows, {ddstats['drug_ids']:,} endpoint IDs, {ddstats['drug_names']:,} names, {ddstats['unordered_pairs']:,} unordered pair groups, {ddstats['exact_duplicate_rows']:,} duplicate rows beyond first exact observations, {ddstats['pairs_multiple_files']:,} pair groups present in multiple files, and {ddstats['self_pairs']} self-pairs. Severity row counts: Major {dd_sev.get('Major',0):,}; Moderate {dd_sev.get('Moderate',0):,}; Minor {dd_sev.get('Minor',0):,}; Unknown {dd_sev.get('Unknown',0):,}.")
    callout(story, styles, "222,383 raw DDInter rows are not 222,383 unique interactions. Raw observations, exact duplicates, severity observations, and unordered canonical pair groups are different counts.")
    heading(story, styles, "DrugBank and RxNorm quality", 2)
    flow_text(story, styles, "The repository's cleaned DrugBank interaction table contains 54,027 rows. The target table contains 677 target records for 134 drugs, with 256 blank action fields. Across 3,817 interaction endpoint IDs, 196 have metadata and 3,621 do not. DrugBank does not supply severity in these tables; the system does not manufacture one. RxNorm's source files are headerless standard terminology tables; this extract contains 18 RxCUIs and 28 strings and is far too small to serve as a universal identity backbone.")
    rx_fields = ["RXCUI", "LAT", "TS", "LUI", "STT", "SUI", "ISPREF", "RXAUI", "SAUI", "SCUI", "SDUI", "SAB", "TTY", "CODE", "STR", "SRL", "SUPPRESS", "CVF"]
    rx_rows = read_rows("datasets/rxnorm/RXNCONSO.csv", headerless=True, names=rx_fields)
    flow_text(story, styles, "RxNorm fields below follow the standard positional RXNCONSO schema observed in the repository. RxCUI identifies a concept; RXAUI identifies a term/atom. This is terminology evidence, not a DDI label.")
    story.append(make_table([["RXCUI", "SAB", "TTY", "CODE", "STR"]] + [[r[k] for k in ("RXCUI", "SAB", "TTY", "CODE", "STR")] for r in rx_rows[:4]], widths=[22*mm, 22*mm, 17*mm, 38*mm, 75*mm], font=6.3))
    rxrel_fields = ["RXCUI1", "RXAUI1", "STYPE1", "REL", "RXCUI2", "RXAUI2", "STYPE2", "RELA", "RUI", "SRUI", "SAB", "SL", "RG", "DIR", "SUPPRESS", "CVF"]
    rxrel_rows = read_rows("datasets/rxnorm/RXNREL.csv", headerless=True, names=rxrel_fields)
    heading(story, styles, "RxNorm relationship sample (RXNREL)", 2)
    flow_text(story, styles, "Representative sample - actual repository data, not synthetic example. These terminology relationships are not drug interaction edges.", "Smallx")
    story.append(make_table([["RXCUI1", "AUI1", "STYPE1", "REL", "RXCUI2", "AUI2", "STYPE2", "RELA", "SAB"]] + [[r[k] for k in ("RXCUI1", "RXAUI1", "STYPE1", "REL", "RXCUI2", "RXAUI2", "STYPE2", "RELA", "SAB")] for r in rxrel_rows[:3]], widths=[19*mm, 19*mm, 15*mm, 14*mm, 19*mm, 19*mm, 15*mm, 29*mm, 22*mm], font=5.8))
    rxnsat_fields = ["RXCUI", "LUI", "SUI", "RXAUI", "STYPE", "CODE", "ATUI", "SATUI", "ATN", "SAB", "ATV", "SUPPRESS", "CVF"]
    rxnsat_rows = read_rows("datasets/rxnorm/RXNSAT.csv", headerless=True, names=rxnsat_fields)
    heading(story, styles, "RxNorm attribute sample (RXNSAT)", 2)
    flow_text(story, styles, "Representative sample - actual repository data, not synthetic example. Attributes describe terminology entries and source-specific codes.", "Smallx")
    story.append(make_table([["RXCUI", "RXAUI", "STYPE", "CODE", "ATN", "SAB", "ATV"]] + [[truncate(r.get(k,""),55) for k in ("RXCUI", "RXAUI", "STYPE", "CODE", "ATN", "SAB", "ATV")] for r in rxnsat_rows[:3]], widths=[19*mm, 20*mm, 15*mm, 28*mm, 30*mm, 21*mm, 38*mm], font=5.8))

    heading(story, styles, "Identity resolution and closure", 2)
    unresolved = read_rows("datasets/audit/final_identity_unresolved.csv")
    coverage = read_rows("datasets/audit/final_identity_coverage.csv")
    closure = {r["metric"]: int(r["count"]) for r in coverage if r.get("metric")}
    candidates = closure.get("total_candidates", 1540)
    confirmed = closure.get("final_confirmed", candidates - len(unresolved))
    unresolved_count = len(unresolved)
    flow_text(story, styles, f"Phase 4.1 records {candidates:,} reviewed candidate mappings: {confirmed:,} confirmed, {unresolved_count} unresolved, 0 rejected and 0 granularity mismatches (confirmed coverage {confirmed/candidates*100:.4f}%). The 11 unresolved entries remain unresolved because the collected exact RxNorm/PubChem evidence did not establish a unique match or a defensible mismatch. They include vaccine/product entries and other names where the exact terminology evidence is insufficient. No fuzzy match is substituted.")
    flow_text(story, styles, "The system first applies conservative text normalization for matching, then uses source identifiers and reviewed/cached external evidence in the frozen resolution records. Candidate generation is not itself identity confirmation. The 11 unresolved rows can be inspected in `datasets/audit/final_identity_unresolved.csv`; their evidence and recommended review action are recorded individually.")
    story.append(make_table([["Identity status", "Count", "Meaning"]], widths=[45*mm, 24*mm, 105*mm]))
    story.append(make_table([["Confirmed", str(confirmed), "Accepted cross-source mappings under recorded evidence."], ["Unresolved", str(unresolved_count), "Insufficient exact identity evidence; preserved without guessing."], ["Rejected / mismatch", "0 / 0", "No candidate was classified as a mismatch in the final closure artifact."]], widths=[45*mm, 24*mm, 105*mm], header=False, font=7))

    heading(story, styles, "5. Provenance-preserving evidence integration")
    flow_text(story, styles, "Phase 5 carries source identifiers and record provenance into the evidence view and canonical DDI relationship layer. DDInter supplies recorded pairs and its severity categories. DrugBank interaction descriptions supply additional evidence, but not a DDInter severity grade. DrugBank target/mechanism records supply biological context; they are not silently converted into DDI labels. RxNorm contributes terminology relations only.")
    flow_text(story, styles, "Absence from the selected sources remains `NO_RECORDED_DDI_EVIDENCE` or equivalent. Unknown source severity remains `OBSERVED_UNKNOWN`. The evidence view avoids a forced all-purpose join on names alone and keeps ambiguous/unresolved mappings visible.")
    # Source-based samples are drawn from canonical integrated outputs.
    datasets = [
        ("DDInter raw", "datasets/ddinter2.0/ddinter_downloads_code_A.csv", ["DDInterID_A", "Drug_A", "DDInterID_B", "Drug_B", "Level"]),
        ("DrugBank interactions", "datasets/integrated/drugbank_interactions.csv", ["drugbank_id_a", "drugbank_name_a", "drugbank_id_b", "drugbank_name_b", "source_record_ids"]),
        ("DrugBank targets", "datasets/integrated/drug_targets.csv", ["canonical_drug_id", "drugbank_id", "target_id", "target_name", "action"]),
        ("DrugBank mechanisms", "datasets/integrated/drugbank_mechanisms.csv", ["drugbank_id", "drug_name", "mechanism", "mechanism_evidence_id"]),
        ("Canonical integrated DDI", "datasets/integrated/canonical_ddi_relationships.csv", ["canonical_pair_id", "canonical_drug_a", "canonical_drug_b", "ddinter_present", "drugbank_present"]),
        ("Integrated evidence view", "datasets/integrated/evidence_view.csv", ["canonical_pair_id", "ddinter_evidence_status", "ddinter_severity", "drugbank_present", "evidence_provenance"]),
    ]
    for title, rel, cols in datasets:
        path = ROOT / rel
        n, fields, samples = file_stats(path)
        heading(story, styles, f"Repository sample — {title}", 2)
        flow_text(story, styles, f"Representative sample — actual repository data, not synthetic example. Source: `{rel}`. Observed CSV rows: {n:,}. Columns shown are a subset of the file schema; displayed long values may be shortened.", "Smallx")
        available = [c for c in cols if c in fields]
        if samples and available:
            table_rows = [[c for c in available]] + [[truncate(row.get(c, ""), 62) for c in available] for row in samples[:2]]
            story.append(make_table(table_rows, font=5.8))
        else:
            flow_text(story, styles, f"Schema fields present: {', '.join(fields[:18])}", "Smallx")

    heading(story, styles, "6. Graph construction and feature engineering")
    flow_text(story, styles, "Phase 6 represents canonical drugs as nodes and recorded interaction relationships as undirected edges. A prediction target edge is removed before features are computed so its presence cannot directly reveal the answer. Pair features are symmetric to avoid dependence on arbitrary drug A/drug B ordering.")
    phase5_pairs = read_rows("datasets/integrated/ddinter_relationships.csv")
    entities = read_rows("datasets/integrated/drug_entities.csv")
    entity_names = {r.get("canonical_drug_id", ""): r.get("ddinter_name") or r.get("drugbank_name") or r.get("canonical_drug_id", "") for r in entities}
    story.append(actual_graph_drawing(phase5_pairs, entity_names))
    story.append(make_table([["Feature", "Definition", "Interpretation and limitation"],
        ["Degree", "deg(v)=|N(v)|; number of adjacent nodes.", "Network connectivity proxy; not pharmacological potency."],
        ["Symmetric degree", "min(deg(A),deg(B)), max(deg(A),deg(B)).", "Order-invariant pair summary."],
        ["Jaccard", "J(A,B)=|N(A)∩N(B)| / |N(A)∪N(B)|.", "Fraction of union neighbors shared; zero if no overlap under implementation."],
        ["Shortest path", "Fewest edges joining A and B in the target-edge-removed feature graph.", "Unreachable/missing topology remains unavailable/missing; no fabricated distance is assigned."],
    ], widths=[30*mm, 69*mm, 75*mm], font=6.7))
    flow_text(story, styles, "An undirected graph supports neighborhood and regimen structure summaries. It is not a causal biological network. If a test drug has no training graph presence, degree/Jaccard/path cannot be computed under the current topology features. In drug-disjoint testing, no pair has both endpoints seen; all test pairs therefore have unavailable topology representation.")

    heading(story, styles, "7. Leakage prevention and positive–unlabeled semantics")
    story.append(make_table([["Safeguard", "Implementation / evidence", "Why it matters"],
        ["Target-edge removal", "Phase 6 removes each evaluated pair from the feature graph before deriving its topology.", "Prevents direct label leakage through the edge being tested."],
        ["Pair split", "Canonical pairs are partitioned across train/validation/test by recorded seeds.", "Prevents the exact same pair being reused across partitions."],
        ["Feature isolation", "Severity, evidence notes, and DrugBank mechanism text are not Phase 7 topology features.", "Separates target labels and post-hoc evidence from predictor inputs."],
        ["Control semantics", "Positive = DDInter-observed. UNOBSERVED_CONTROL = sampled absent from selected sources.", "Absence is unlabelled, not a confirmed non-interaction."],
        ["Audits", "Phase 7 records leakage audit checks; all 11 reported PASS.", "Auditable safeguards make evaluation assumptions inspectable."],
    ], widths=[32*mm, 75*mm, 67*mm], font=6.6))
    callout(story, styles, "Known positive = recorded interaction evidence. UNOBSERVED_CONTROL = sampled absence from available tables. UNOBSERVED_CONTROL ≠ proven negative.")

    heading(story, styles, "8. Models, evaluation, and results")
    flow_text(story, styles, "Phase 7 benchmarks a prevalence/majority baseline, Logistic Regression, Decision Tree, Random Forest, and HistGradientBoostingClassifier using degree, Jaccard, and shortest-path topology features. These are CPU-suitable classical models and are compared under the repository's pair-level and drug-disjoint protocols. Average precision (AP) is primary because the sampled test prevalence is high; AUROC, Precision@K, Brier score, calibration, bootstrap intervals, seeds, ablations, and fit timing are also reported.")
    model_rows = read_rows("datasets/modeling/phase7_model_results.csv")
    chart = bar_chart(model_rows)
    story.append(chart)
    # Display actual aggregate metrics in compact form, reading results as stored.
    metric_lookup = {(r["split_strategy"], r["model"], r["metric"]): r for r in model_rows}
    order = ["Majority", "LogisticRegression", "DecisionTree", "RandomForest", "HistGradientBoosting"]
    tab = [["Pair-holdout model", "AP mean ± SD", "AUROC mean ± SD", "Role"]]
    for model in order:
        ap = metric_lookup.get(("PAIR_HOLDOUT", model, "average_precision"), {})
        auc = metric_lookup.get(("PAIR_HOLDOUT", model, "auroc"), {})
        role = "Prevalence baseline" if model == "Majority" else "Topology benchmark"
        tab.append([model, f"{float(ap.get('mean',0)):.4f} ± {float(ap.get('std',0)):.4f}", f"{float(auc.get('mean',0)):.4f} ± {float(auc.get('std',0)):.4f}", role])
    story.append(make_table(tab, widths=[48*mm, 42*mm, 42*mm, 42*mm], font=6.8))
    flow_text(story, styles, "The benchmark report gives pair-level prevalence AP 0.8890. The best single seed-2026 nontrivial AP is HistGradientBoosting at 0.9789 with 95% bootstrap AP CI 0.9773–0.9805. Aggregate mean is approximately 0.9790. This is average precision under the declared positive-vs-unobserved-control split, not accuracy and not clinical performance.")
    heading(story, styles, "Drug-disjoint evaluation: the decisive limitation", 2)
    flow_text(story, styles, "Under the drug-disjoint test split, AP is 0.8816 for the models, approximately the sampled positive prevalence; AUROC is approximately 0.5. The test has 0 examples with both endpoints seen, 32,806 partial/one-endpoint rows, and 10,439 with neither endpoint represented. Since all four topology features require both endpoints, the topology representation is unavailable for every example. The models collapse toward prevalence-level ranking. This means the current topology-only model did not demonstrate meaningful generalization to unseen drugs under this design.")
    callout(story, styles, "This weak drug-disjoint result is a core scientific finding. Reporting it plainly makes the project's claims more credible and prevents pair-holdout AP from being misread as unseen-drug performance.")
    heading(story, styles, "Ablation, calibration, and conceptual tree", 2)
    ablations = read_rows("datasets/modeling/phase7_ablation_results.csv")
    abl = [r for r in ablations if r.get("split_strategy") == "PAIR_HOLDOUT" and r.get("seed") == "2026" and r.get("model") in {"LogisticRegression", "DecisionTree"}]
    story.append(make_table([["Model", "Feature set", "AP", "AUROC"]] + [[r["model"], r["feature_set"], f"{float(r['average_precision']):.4f}", f"{float(r['auroc']):.4f}"] for r in abl], widths=[45*mm, 52*mm, 38*mm, 38*mm], font=6.8))
    flow_text(story, styles, "Ablations show degree-only Logistic Regression AP around 0.9695, degree+Jaccard around 0.9726, and degree+Jaccard+shortest-path around 0.9728. Jaccard provides the largest gain beyond degree-only in this comparison; shortest-path adds relatively little. Reliability plots and Brier values are in `phase7_calibration_results.csv`; the report notes drug-disjoint Brier is worse than prevalence due out-of-distribution/missing topology. Feature importance is predictive association, not causal evidence.")
    story.append(conceptual_tree_drawing())
    flow_text(story, styles, "The repository contains Decision Tree aggregate metrics and model summaries, but no serialized fitted Decision Tree estimator with exact split thresholds. The illustration above is intentionally conceptual and contains no fabricated thresholds.")

    heading(story, styles, "9. Regimen-level analysis")
    flow_text(story, styles, "Phase 8 generates all unordered pairs and reports source-supported counts, severity counts, evidence coverage, interaction density, interacting drug count, maximum interaction degree, central node, connected components and largest cluster. The interface does not sum model scores into a regimen risk because the scores are not clinically calibrated and such a sum is not validated.")
    story.append(make_table([["Regimen size", "Unique pairs", "What expands"], ["2 medicines", "1", "Single pair."], ["3 medicines", "3", "Three pairwise checks."], ["4 medicines", "6", "Six pairwise checks and possible network structure."], ["5 medicines", "10", "Current supported maximum; at most ten pair records."]], widths=[47*mm, 36*mm, 91*mm], font=7))
    summary_rows = read_rows("datasets/regimen/regimen_summary.csv")
    examples_summary = [r for r in summary_rows if r.get("example_case") in {"EX_MAJOR", "EX_UNKNOWN", "EX_NO_RECORD", "EX_MIXED"}]
    if examples_summary:
        selected = examples_summary[:4]
        story.append(make_table([["Example", "Input count", "Pairs", "Observed", "Evidence coverage", "Largest cluster"]] + [[r.get("example_case",""), r.get("input_medicine_count",""), r.get("total_pairs",""), r.get("observed_interaction_pairs",""), r.get("evidence_coverage",""), r.get("largest_interacting_cluster_drug_count","")] for r in selected], widths=[30*mm, 25*mm, 20*mm, 23*mm, 37*mm, 39*mm], font=6.4))
    flow_text(story, styles, "Effective unique medicine count can be lower than raw input count when different inputs resolve to the same canonical identity. The API reports duplicate relationships and does not create an artificial pair. Unresolved inputs are visible and excluded from unsupported evidence joins.")

    heading(story, styles, "10. Mechanistic XAI")
    flow_text(story, styles, "Phase 9 deterministically reports relationship types, evidence level, shared target identifiers, target-action relation, selected mechanism text, provenance, XAI status, and explanatory text. It uses existing source outputs/rules and never generates a new biological claim. A shared target can support a biological relationship hypothesis, but does not establish a clinical DDI. The target/mechanism explanation is post-hoc biological context and does not expose the internal decision process of the Phase 7 topology-only classifier.")
    xai_rows = read_rows("datasets/xai/pairwise_explanations.csv")
    xai_examples = []
    preferred_pairs = [("Ketorolac", "Etanercept"), ("Tofacitinib", "Everolimus"), ("Abacavir", "Acamprosate")]
    for a, b in preferred_pairs:
        row = next((r for r in xai_rows if {r.get("drug_a"), r.get("drug_b")} == {a, b}), None)
        if row:
            xai_examples.append(row)
    if xai_examples:
        cols = ["drug_a", "drug_b", "ddi_status", "mechanistic_relation", "mechanistic_evidence_level", "shared_targets", "xai_status"]
        story.append(make_table([["Drug A", "Drug B", "DDI status", "Relation", "Level", "Shared targets", "XAI status"]] + [[truncate(r.get(k,""),40) for k in cols] for r in xai_examples], widths=[23*mm, 24*mm, 25*mm, 36*mm, 21*mm, 28*mm, 25*mm], font=5.6))
    flow_text(story, styles, "The website presents Explainable AI (XAI) as source-linked deterministic rules layered on the frozen Phase 9 outputs. R1/R2 use the captured FDA examples table; R3 uses local Phase 5 target/action rows. The R3 label states that shared-target overlap is not a documented interaction and the graph uses a dashed potential-evidence edge. The local target rows have file/record provenance but do not authenticate an upstream DrugBank release. Missing mechanism evidence does not prove that no mechanism exists.")

    heading(story, styles, "11. API, validation, and terminal demo")
    flow_text(story, styles, "The active website and terminal demo use a Python standard-library `http.server` API and the same v2 analysis service (Python 3.10+; no third-party runtime dependency). Identity, evidence, and mechanism tables are read into bounded lookups once at startup. The API accepts `POST /analyze` JSON plus `/health` and exact-prefix `/suggest`, caps request body size, validates content type and JSON shape, returns stable error codes, logs request timestamp/id/count/result without medicine names, and hides Python tracebacks from normal responses. Identity resolution is exact through confirmed Phase 4.1 mappings and explicit RxNorm relationships. To regenerate this PDF, the separate dossier builder needs ReportLab (`python -m pip install reportlab`); that package is not needed to run the system.")
    story.append(Preformatted('{"medicines": ["Nortriptyline", "Vemurafenib"]}', ParagraphStyle("codex", fontName="Courier", fontSize=8, leading=11, backColor=colors.HexColor("#F1F4F5"), borderPadding=6)))
    ex = results.get(("Nortriptyline", "Vemurafenib"), {})
    sanitized = {k: ex.get(k) for k in ("status", "input_resolution", "regimen", "limitations")}
    if sanitized.get("input_resolution"):
        sanitized["input_resolution"] = {k: sanitized["input_resolution"].get(k) for k in ("original_inputs", "effective_drug_count", "unresolved_medicines", "duplicate_inputs")}
    if sanitized.get("regimen"):
        sanitized["regimen"] = {k: sanitized["regimen"].get(k) for k in ("pair_count", "verdict_counts", "highest_observed_severity", "review_priority_drug")}
    story.append(Preformatted(json.dumps(sanitized, ensure_ascii=False, indent=2, default=str)[:2400], ParagraphStyle("jsonx", fontName="Courier", fontSize=5.8, leading=7, backColor=colors.HexColor("#F1F4F5"), borderPadding=5)))
    flow_text(story, styles, "Validation rejects 0/1 or more than 5 names, wrong JSON types, empty strings, exact repeated strings, malformed JSON, and duplicate canonical identities. Unresolved identities are reported as `CANNOT_ASSESS`; no fuzzy corrections are applied. `terminal_demo.py` asks for the count and medicine names, then renders the same v2 pair and regimen response as the website.")
    heading(story, styles, "12. Testing, reproducibility, and performance")
    flow_text(story, styles, "The Phase 10 suites cover count/type/empty/duplicate validation, identity resolution and unresolved names, evidence classes including unknown and DrugBank-only, model available/unavailable, XAI evidence/no-evidence, order invariance, end-to-end analysis, and equality against frozen Phase 8/9 values. The final result is read from `app/test_results.csv` at dossier-build time. A sandbox may deny local loopback sockets; when so, an HTTP server test is skipped while direct request-handler validation remains covered.")
    if test_rows:
        story.append(make_table([["Test record", "Status", "Details"]] + [[r.get("test_id",""), r.get("status",""), truncate(r.get("details",""),140)] for r in test_rows], widths=[65*mm, 20*mm, 89*mm], font=6.7))
    perf = read_rows("reports/web_performance.csv")
    if perf:
        story.append(make_table([["Measurement", "Startup s", "Median analysis s", "Peak working set MB"]] + [[r.get("measurement",""), r.get("startup_seconds",""), r.get("analysis_median_seconds",""), r.get("peak_working_set_mb","")] for r in perf], widths=[47*mm, 34*mm, 45*mm, 48*mm], font=6.6))
    phase7_bytes = (DATA / "modeling" / "phase7_test_predictions.csv").stat().st_size
    flow_text(story, styles, f"The v2 performance report separates data-cache startup from analysis latency. In this dossier build the v2 service startup time was {startup:.3f} seconds. The active website does not load the Phase 6/7 prediction tables; it is CPU-only and does not use a GPU or distributed runtime. The earlier regression-comparison API remains separate and may load the large Phase 7 table.")
    flow_text(story, styles, "Reproducibility is supported by build manifests, SHA-256 integrity reports, stable sorting/IDs, repeated deterministic builds, Phase 8/9 regression checks, and frozen input snapshots. The repository documents earlier repeatability: Phase 4.1 three byte-identical builds; Phase 5 fifteen output files; Phase 6 two builds; Phase 7 two runs; Phase 8 three builds; Phase 9 eleven artifacts across three builds. These are reported claims from existing repository reports and should be interpreted within each phase's input/version scope.")

    heading(story, styles, "13. Research orientation and competitive positioning")
    flow_text(story, styles, "Published DDI systems use molecular similarity/fingerprints, graph neural networks, biomedical knowledge graphs, multi-view learning, and relation-specific prediction. DeepDDI predicts interaction types from drug structural similarity profiles. DPDDI uses molecular/network features and deep learning. DDI-GCN uses molecular graph convolution and attention for interaction/mechanism prediction. SumGNN and KnowDDI use knowledge subgraphs/paths and knowledge-graph context for multi-type prediction and explanations. These are algorithmic/model contributions; GBDIRSS should not claim superiority over them.")
    story.append(make_table([["Work/system", "Representation / method", "Interpretation boundary", "GBDIRSS distinction"],
        ["DeepDDI (Ryu et al., 2018)", "Structural similarity profiles + deep neural network; multi-type DDI.", "Study task and split govern reported metrics.", "GBDIRSS focuses on evidence integration, small-regimen outputs, and frozen pipeline audit."],
        ["DPDDI (Feng et al., 2020)", "Deep predictor using molecular/network feature information.", "Benchmark values are not directly comparable across datasets/splits.", "GBDIRSS uses simpler topology-only features and explicitly reports weak drug-disjoint result."],
        ["DDI-GCN (Zhong et al., 2023)", "Graph convolution over molecular structures with attentive substructure interpretation.", "Molecular-graph learning differs from GBDIRSS's DDI topology features.", "No universal superiority claim; GBDIRSS emphasizes provenance and uncertainty."],
        ["SumGNN (Yu et al., 2021)", "Knowledge subgraph summarization for multi-typed DDI with reasoning paths.", "Depends on external knowledge graph and benchmark setup.", "GBDIRSS has deterministic source-backed rules, not learned KG explanations."],
        ["KnowDDI (Wang et al., 2024)", "Adaptive knowledge subgraph learning with path-oriented explanation.", "Model explanation is tied to its learned subgraph system.", "Phase 9 explanations are separate post-hoc biological evidence."],
        ["GBDIRSS", "Provenance-aware sources + exact identity closure + topology benchmark + regimen/API.", "Research/engineering prototype; no clinical validation; weak cold-start result.", "Contribution is workflow integration, auditability, and explicit uncertainty."],
    ], widths=[34*mm, 54*mm, 44*mm, 44*mm], font=5.9))
    flow_text(story, styles, "The 2025 review by Xia et al. surveys deep-learning DDI approaches and categorizes methodological families; it supports the conclusion that DDI modeling is an active, heterogeneous field, not that this project is novel by algorithm alone. Generalization literature also warns that random/pair splits can overstate performance on unseen drugs. GBDIRSS's own drug-disjoint failure aligns with this evaluation concern.")
    heading(story, styles, "Research contribution and novelty: balanced assessment", 2)
    story.append(make_table([["Assessment", "Judgment"],
        ["Strong", "Frozen staged artifacts; provenance-aware joins; exact identity decisions; target-edge controls; sampled-unlabeled semantics; order-invariant regimen analysis; explicit missingness; deterministic API/XAI outputs."],
        ["Moderate", "The system is CPU-oriented and reproducible; pair-holdout topology offers signal against sampled controls; the regimen interface makes evidence statuses easier to inspect."],
        ["Weak", "Small RxNorm extract; 3,621/3,817 endpoints lack metadata; sparse mechanisms; large startup artifact; compressed/legacy code remains; novelty is primarily integration."],
        ["Not demonstrated", "Clinical risk calibration, prospective patient outcomes, broad unseen-drug generalization, true-negative classification, universal DDI coverage, causality from targets."],
        ["Do not claim", "98% accuracy; clinical DDI predictor; safe/no-risk recommendation; 100% safety; unseen-drug success; shared-target causality; model-internal explanation from Phase 9."],
    ], widths=[35*mm, 141*mm], font=6.7))

    heading(story, styles, "14. Limitations, safety, and future research")
    story.append(make_table([["Limitation", "Why it matters", "Current mitigation", "Future research"],
        ["No clinical calibration/validation", "Ranking/evidence cannot quantify patient-specific harm.", "Explicit research-only language and no clinical probability claim.", "Clinician-reviewed outcomes, prospective external validation, calibration."],
        ["Drug-disjoint topology failure", "Current features do not generalize when nodes are unseen.", "Dedicated drug-disjoint report; no generalization claim.", "Inductive chemical/biological features and strict cold-start evaluation."],
        ["Unverified negatives", "Controls may contain unrecorded true interactions.", "UNOBSERVED_CONTROL kept distinct from negative.", "Better negative/control construction and sensitivity analyses."],
        ["Incomplete sources/metadata", "Evidence and identity coverage are uneven.", "Source-specific provenance and unresolved status preserved.", "Verified broader terminology, versioned data, expert curation."],
        ["Sparse mechanism/target data", "XAI absent for many pairs and can be misread causally.", "Deterministic evidence status and caveats.", "Richer evidence and human expert evaluation."],
        ["2–5 medicine interface", "Only small regimens are currently in scope.", "Hard 2–5 validation; max 10 pairs.", "Larger regimen and higher-order interactions require separate validation."],
        ["Large prediction file / startup", "~195 MB CSV raises load time and memory (~1 GB measured peak).", "Read-only cache loaded once; retain required persisted rows.", "Safe indexed storage only after exact regression parity."],
        ["Legacy code and dependencies", "Separate prototype can confuse users or be unsafe to run.", "Labels, docs and README identify it as historical.", "Move to inert archive after references and provenance are reviewed."],
    ], widths=[36*mm, 48*mm, 46*mm, 46*mm], font=5.9))
    flow_text(story, styles, "Future directions are proposals, not implemented results: broader identity terminology; larger verified data sources; temporal and external validation; better control construction; inductive features for unseen drugs; calibrated clinical models; richer weighted/heterogeneous graphs; stronger mechanistic evidence; larger regimen studies; clinician-in-the-loop review. More complex GNNs or language models would not solve label, identity, coverage, or cold-start validity automatically.")
    callout(story, styles, "Interpretation rules that must never be violated: Unknown severity ≠ safe. No recorded evidence ≠ no interaction. UNOBSERVED_CONTROL ≠ true negative. Model score ≠ clinical probability. Shared target ≠ proven DDI. Phase 9 post-hoc XAI ≠ Phase 7 model internals. High AP ≠ 98% accuracy. Drug-disjoint failure must remain visible. Identity uncertainty remains visible. DrugBank receives no invented DDInter severity.")

    heading(story, styles, "15. Security, privacy, and responsible use")
    flow_text(story, styles, "The interface accepts only a bounded JSON object with medicine strings and does not interpret user text as a filesystem path, shell command, SQL statement, or Python expression. Request bodies have a size ceiling; server errors are sanitized; logging records request identifier, UTC timestamp, count, validation/outcome/error status and omits medicine names. No patient identifiers are requested. The response clearly distinguishes evidence coverage from safety and gives no treatment recommendation.")
    flow_text(story, styles, "Operational caveat: this remains an academic prototype with no authentication, deployment hardening, clinical validation, or safety monitoring. The loopback default is suitable for local demonstration, not public deployment without a separate security review.")

    heading(story, styles, "16. Repository structure and source disposition")
    tree = """GBDIRSS/
├── datasets/
│   ├── audit/         source audit, identity closure, provenance reports
│   ├── ddinter2.0/    source interaction CSVs
│   ├── drugbank/      source and cleaned interactions/targets/metadata
│   ├── integrated/    Phase 5 canonical evidence and provenance
│   ├── graph/         Phase 6 graph, features, splits, audits
│   ├── modeling/      Phase 7 benchmarks, results, 195 MB predictions
│   ├── regimen/       Phase 8 engine, pair/regimen outputs and tests
│   ├── rxnorm/        small RxNorm terminology extract
│   └── xai/           Phase 9 rules, target network and explanations
├── app/           v2 validation, data cache, service, API, tests, reports
├── frontend/          static v2 website and locally bundled graph library
├── backend/           legacy exploratory API and data (not Phase 10)
├── data/              legacy curated prototype input tables
├── run_web.py  active website/API entry point
├── terminal_demo.py   interactive wrapper over the same v2 service
├── run_api.py     earlier model-enabled API for regression comparison
├── scripts/           final dossier builder
├── reports/           final audit and scorecard outputs
├── docs/              research references and archival notes
├── output/pdf/        final rendered dossier
└── README.md          quickstart and research interpretation"""
    story.append(Preformatted(tree, ParagraphStyle("treex", fontName="Courier", fontSize=6.8, leading=9, backColor=colors.HexColor("#F4F6F7"), borderPadding=6)))
    important = [
        ["Path", "Purpose", "Frozen/runtime role"],
        ["datasets/audit/final_identity_resolution.csv", "Reviewed final identity mappings.", "Frozen identity evidence."],
        ["datasets/integrated/canonical_ddi_relationships.csv", "Canonical pair and source evidence layer.", "Frozen evidence output."],
        ["datasets/graph/phase6_build.py", "Leakage-controlled graph construction.", "Frozen scientific builder."],
        ["datasets/modeling/phase7_benchmark.py", "CPU benchmark and split evaluation.", "Frozen scientific builder."],
        ["pipeline/regimen/engine.py", "Pair and regimen rules.", "Dynamically loaded by Phase 10; preserve path."],
        ["pipeline/mechanism/frozen_xai.py", "Deterministic mechanism rules.", "Dynamically loaded by Phase 10; preserve path."],
        ["app/analysis_service.py", "Coordinates exact identity, frozen Phase 8 evidence, mechanism rules, and verdicts.", "Active runtime."],
        ["app/api.py", "Bounded standard-library web/API routes and static assets.", "Active runtime."],
        ["run_terminal.py", "Interactive wrapper over the current v2 service.", "Active runtime."],
        ["app/analysis_service_model.py", "Earlier model-enabled adapter and frozen Phase 8/9 comparison.", "Regression comparison only."],
        ["backend/app/*.py", "Earlier separate prototype.", "Historical only; not validated Phase 10."],
        ["paper_model.py / rebuild.ps1", "Historical experiment / project history.", "Do not execute as part of the supported workflow."],
    ]
    story.append(make_table(important, widths=[68*mm, 57*mm, 51*mm], font=6.0))
    flow_text(story, styles, "No phase files were renamed because stable paths are referenced by dynamic imports, build scripts and integrity reports. `run_api.py` and `terminal_demo.py` remain the user-facing entry points. The final audit CSV has per-file size, SHA-256, empty status, role and disposition.")

    heading(story, styles, "17. Algorithm and metric reference")
    story.append(make_table([["Method / metric", "Purpose", "Input → output", "Advantage", "Limitation"],
        ["Normalization / exact mapping", "Resolve only supported identity candidates.", "Name → canonical identity or unresolved.", "Repeatable, auditable.", "No fuzzy recall; terminology extract limited."],
        ["Undirected graph", "Represent recorded DDI pairs.", "Canonical links → nodes/edges.", "Supports network features/cluster summaries.", "Not a causal or complete biological graph."],
        ["Degree", "Count neighbors.", "Node → integer.", "Simple connectivity.", "Popularity/coverage confounding."],
        ["Jaccard", "Compare neighbor overlap.", "Two neighbor sets → [0,1].", "Symmetric, normalized overlap.", "Cannot show mechanism; sparse topology."],
        ["Shortest path", "Measure graph distance.", "Two nodes → edge count/unavailable.", "Captures indirect topology.", "Disconnected paths are missing; not clinical risk."],
        ["Logistic Regression", "Linear baseline.", "Scaled/imputed topology → ranking score.", "Fast/interpretable coefficients.", "Linear boundary and distribution sensitivity."],
        ["Decision Tree", "Nonlinear shallow baseline.", "Topology → class/score.", "Human-readable model family.", "No persisted fitted tree artifact here."],
        ["Random Forest", "Ensemble nonlinear benchmark.", "Topology → score.", "Robust nonlinear comparison.", "Less transparent; no cold-start gain."],
        ["HistGradientBoosting", "Efficient boosting benchmark.", "Topology → ranking score.", "Strong pair-holdout AP, CPU-feasible.", "Not clinically calibrated; no drug-disjoint lift."],
        ["AP", "Precision-recall ranking summary.", "Scores + binary sampled labels → scalar.", "Useful with class imbalance.", "Depends on prevalence/control sampling."],
        ["AUROC", "Pairwise ranking separation.", "Scores + labels → 0–1.", "Threshold-independent ranking.", "Does not establish calibration or clinical utility."],
        ["Precision@K", "Top-ranked fraction of observed labels.", "Top K pairs → precision.", "Screening queue measure.", "Depends on sampled labels and deterministic ties."],
        ["Brier / bootstrap CI", "Calibration error / resampling uncertainty.", "Scores/labels → error/interval.", "Adds uncertainty checks.", "Calibration under controls does not equal clinical calibration."],
        ["Regimen aggregation", "Summarize pair evidence/network.", "Pairs → counts/coverage/components.", "Captures multi-pair structure.", "No validated combined patient-harm function."],
        ["Mechanistic rules", "Attach target/mechanism support.", "Evidence records → deterministic explanation.", "Traceable and repeatable.", "Sparse; not causality or model rationale."],
    ], widths=[31*mm, 34*mm, 42*mm, 34*mm, 35*mm], font=5.3))

    heading(story, styles, "18. Explain the project in 60 seconds, 2 minutes, and 5 minutes")
    heading(story, styles, "60-second explanation", 2)
    flow_text(story, styles, "GBDIRSS is a research prototype for analyzing evidence around a small group of medicines. It uses exact reviewed identity mappings to reduce name confusion, integrates DDInter interaction/severity records and DrugBank interaction/biological context with provenance, and represents recorded pairs as a graph. Phase 7 tests simple topology models while removing target-edge leakage and treating absent records as unverified controls. Phase 8 summarizes every pair in a 2–5 medicine regimen, and Phase 9 adds deterministic target/mechanism evidence. The system has a terminal demo and local JSON API. Pair-holdout AP is high relative to the sampled prevalence, but the drug-disjoint AUROC is about 0.5, so unseen-drug generalization was not established. It is not clinically validated.")
    heading(story, styles, "2-minute technical explanation", 2)
    flow_text(story, styles, "Input names pass through strict type/count/duplicate validation and a frozen exact identity layer. Unresolved names remain unresolved. For resolved drugs, the Phase 8 engine generates n(n−1)/2 canonical unordered pairs and looks up Phase 5 source-provenance evidence. Phase 7 model scores appear only when persisted prediction and topology availability conditions are met; the score is a ranking signal, not probability of harm. Phase 8 outputs evidence coverage, severity counts, interaction density, centrality/degree and cluster structure. Phase 9 uses deterministic rules over selected target and mechanism records; this does not explain the internal Phase 7 model. Phase 10 caches read-only lookup tables and adapts the scientific layers into a standard-library API and human-readable terminal output. Regression assertions compare selected regimen/pair/XAI values to frozen outputs. The key limitation is the drug-disjoint run: topology is missing for every test case and the AUROC is at chance level.")
    heading(story, styles, "5-minute research explanation", 2)
    flow_text(story, styles, "The research motivation is that DDI prediction can appear strong under pairwise random splits when the graph already contains information about the drugs or target edge. This project therefore separates identity, evidence, features and model evaluation. DDInter provides recorded pairs and severity categories; DrugBank contributes interaction text and biological targets/mechanisms, but no invented severity; the RxNorm extract contributes terminology evidence. Phase 4.1 closes identity candidates with 1,529 confirmed and 11 unresolved mappings. Phase 5 preserves source provenance. Phase 6 uses an undirected canonical graph and edge-removed degree/Jaccard/shortest-path features. Phase 7 compares prevalence, logistic regression, decision tree, random forest and histogram gradient boosting under pair and drug-disjoint designs, with AP, AUROC, Precision@K, Brier, calibration, ablation and repeatability checks. Pair-holdout AP≈0.979 looks strong but is evaluated against positive-vs-unobserved-control labels, with prevalence AP≈0.889. Drug-disjoint AP≈0.8816 equals prevalence and AUROC≈0.5 because none of the held-out pairs has both nodes present. The right conclusion is no demonstrated unseen-drug generalization, rather than a broad claim of predictive success. Phases 8–10 add structured regimen/evidence outputs and interface engineering; Phase 9 gives transparent but sparse post-hoc biological context. The contribution is a reproducible pipeline with explicit semantic safeguards and evaluation honesty. Clinical validation, external outcomes, true negatives, and robust cold-start learning remain future work.")

    heading(story, styles, "19. Viva-ready questions and answers")
    viva = [
        ("Why use a graph?", "It represents recorded pair relations and supports neighborhood/path and regimen-network summaries; this is not a causal pharmacology graph."),
        ("Why not only count pairs?", "Counts omit severity, evidence coverage, identity uncertainty and whether interactions cluster around a medicine."),
        ("Why Jaccard?", "It compares shared neighbors normalized by the union, producing a symmetric overlap signal."),
        ("Why shortest path?", "It captures indirect graph proximity; it is unavailable for disconnected/unseen nodes and is not clinical risk."),
        ("Why remove the target edge?", "Otherwise its presence can directly leak whether the target pair was already observed."),
        ("What is leakage?", "Information from the target label or test data entering the training/features, inflating evaluation."),
        ("Why is AP high?", "The positive prevalence is already about 0.889; AP must be compared with that baseline and interpreted under this split."),
        ("Why weak drug-disjoint performance?", "All held-out pairs lack both-endpoint topology; features are missing and ranking collapses to prevalence."),
        ("Why isn't absence a negative?", "The source tables are incomplete; no record can reflect missing coverage rather than no interaction."),
        ("Why DDInter, DrugBank, RxNorm?", "They provide complementary DDI/severity, interaction/biology, and terminology roles; these roles remain separate."),
        ("Why exact identity?", "It avoids silent spelling corrections/false joins; insufficient matches remain unresolved."),
        ("Why deterministic XAI?", "Every explanation can be traced to the selected records and explicit rules, though evidence is sparse."),
        ("Does shared target prove a DDI?", "No. It is biological context and not evidence of clinical causality by itself."),
        ("Why only five medicines?", "It is the validated interface scope, capped at ten pairs; larger regimens need separate product/evaluation work."),
        ("Why CPU only?", "The existing benchmarks use lightweight classical models and small feature vectors; no GPU is necessary."),
        ("What is novel?", "The defensible contribution is integration, provenance, leakage/label discipline, regimen reporting, and reproducibility—not a new algorithm."),
        ("Is it clinically validated?", "No. It is a research/engineering prototype without clinical calibration or outcomes validation."),
        ("What next?", "Improve cold-start representation and control construction, broaden identity/biological coverage, and evaluate externally with experts."),
    ]
    story.append(make_table([["Question", "Short answer"]] + [[q, a] for q, a in viva], widths=[48*mm, 128*mm], font=6.4))

    heading(story, styles, "20. Final technical scorecard and project maturity")
    scorecard_rows = read_rows("reports/final_scorecard.csv")
    story.append(make_table([["Dimension", "/10", "Evidence and caveat"]] + [[r["dimension"], r["score_out_of_10"], truncate(r["evidence_and_caveat"],180)] for r in scorecard_rows], widths=[39*mm, 17*mm, 120*mm], font=6.2))
    flow_text(story, styles, "Maturity classification: research/engineering prototype. It is not production-ready or publication-ready without further independent review, and it is not clinically validated. A reasonable summary of the work is an auditable integration prototype with strong process discipline in several areas and a clear cold-start limitation. The scorecard is an evidence judgment, not a standardized benchmark.")

    heading(story, styles, "21. References and source reliability")
    refs = [
        "1. Ryu JY, Kim HU, Lee SY. Deep learning improves prediction of drug–drug and drug–food interactions. Proceedings of the National Academy of Sciences. 2018;115(18):E4304–E4311. DOI: 10.1073/pnas.1803294115. https://doi.org/10.1073/pnas.1803294115",
        "2. Feng YH, Zhang SW, Shi JY. DPDDI: a deep predictor for drug-drug interactions. BMC Bioinformatics. 2020;21:419. DOI: 10.1186/s12859-020-03724-x. https://doi.org/10.1186/s12859-020-03724-x",
        "3. Zhong Y, Zheng H, Chen X, et al. DDI-GCN: Drug-drug interaction prediction via explainable graph convolutional networks. Artificial Intelligence in Medicine. 2023;144:102640. DOI: 10.1016/j.artmed.2023.102640. https://doi.org/10.1016/j.artmed.2023.102640",
        "4. Yu Y, Huang K, Zhang C, Glass LM, Sun J, Xiao C. SumGNN: multi-typed drug interaction prediction via efficient knowledge graph summarization. Bioinformatics. 2021;37(18):2988–2995. DOI: 10.1093/bioinformatics/btab207. https://doi.org/10.1093/bioinformatics/btab207",
        "5. Wang Y, Yang Z, Yao Q. Accurate and interpretable drug-drug interaction prediction enabled by knowledge subgraph learning. Communications Medicine. 2024;4:61. DOI: 10.1038/s43856-024-00486-y. https://doi.org/10.1038/s43856-024-00486-y",
        "6. Xia Y, Xiong A, Zhang Z, Zou Q, Cui F. A comprehensive review of deep learning-based approaches for drug–drug interaction prediction. Briefings in Functional Genomics. 2025;24:elae052. DOI: 10.1093/bfgp/elae052. https://doi.org/10.1093/bfgp/elae052",
        "7. Kpanou R, Osseni MA, Tossou P, Laviolette F, Corbeil J. On the robustness of generalization of drug-drug interaction models. BMC Bioinformatics. 2021;22:477. DOI: 10.1186/s12859-021-04398-9. https://doi.org/10.1186/s12859-021-04398-9",
        "8. Zitnik M, Agrawal M, Leskovec J. Modeling polypharmacy side effects with graph convolutional networks. Bioinformatics. 2018;34(13):i457–i466. DOI: 10.1093/bioinformatics/bty294. https://doi.org/10.1093/bioinformatics/bty294",
        "9. Knox C, Wilson M, Klinger CM, et al. DrugBank 6.0: the DrugBank Knowledgebase for 2024. Nucleic Acids Research. 2024;52(D1):D1265-D1275. DOI: 10.1093/nar/gkad976. https://doi.org/10.1093/nar/gkad976",
        "10. Tian Y, Yi J, Wang N, Wu C, Peng J, Liu S, Yang G, Cao D. DDInter 2.0: an enhanced drug interaction resource with expanded data coverage, new interaction types, and improved user interface. Nucleic Acids Research. 2025;53(D1):D1356-D1362. DOI: 10.1093/nar/gkae726. PMID: 39180399. https://doi.org/10.1093/nar/gkae726",
        "11. National Library of Medicine. RxNorm Overview. https://www.nlm.nih.gov/research/umls/rxnorm/overview.html",
        "12. Nelson SJ, Zeng K, Kilbourne J, Powell T, Moore R. Normalized names for clinical drugs: RxNorm at 6 years. Journal of the American Medical Informatics Association. 2011;18(4):441-448. DOI: 10.1136/amiajnl-2011-000116. https://doi.org/10.1136/amiajnl-2011-000116",
        "13. Davis AP, Grondin CJ, Johnson RJ, et al. The Comparative Toxicogenomics Database: update 2021. Nucleic Acids Research. 2021;49(D1):D1138–D1143. DOI: 10.1093/nar/gkaa891. https://doi.org/10.1093/nar/gkaa891",
        "14. Lundberg SM, Lee SI. A unified approach to interpreting model predictions. Advances in Neural Information Processing Systems. 2017;30. https://papers.nips.cc/paper/7062-a-unified-approach-to-interpreting-model-predictions",
        "15. Saito T, Rehmsmeier M. The precision-recall plot is more informative than the ROC plot when evaluating binary classifiers on imbalanced datasets. PLoS ONE. 2015;10(3):e0118432. DOI: 10.1371/journal.pone.0118432. https://doi.org/10.1371/journal.pone.0118432",
        "16. Scikit-learn developers. HistGradientBoostingClassifier, DecisionTreeClassifier, RandomForestClassifier, LogisticRegression and average precision documentation. https://scikit-learn.org/stable/",
    ]
    for reference in refs:
        flow_text(story, styles, esc(reference), "Smallx")
    callout(story, styles, "Source reliability note: publication metadata and DOIs were checked against PubMed, publisher pages, or DOI records where available; RxNorm roles use NLM documentation. Dataset sample values/counts in this dossier are independently read from the repository snapshot. Literature metrics are not compared as if they shared datasets, labels, or split protocols.")

    heading(story, styles, "Appendix A. Real repository data samples")
    flow_text(story, styles, "Every table is a representative sample from the exact file named; values are not synthesized. This appendix includes raw, integrated, graph/model, regimen and XAI tables.")
    appendix_sets = [
        ("Phase 6 prediction dataset", "datasets/graph/phase6_prediction_dataset.csv", ["example_id", "drug_a_name", "drug_b_name", "split_strategy", "label_status", "degree_min", "jaccard", "shortest_path", "feature_availability"]),
        ("Phase 7 test predictions", "datasets/modeling/phase7_test_predictions.csv", ["example_id", "split_strategy", "drug_a_name", "drug_b_name", "label", "model", "score"]),
        ("Phase 8 pairwise results", "datasets/regimen/pairwise_regimen_results.csv", ["regimen_id", "pair_id", "input_drug_a", "input_drug_b", "ddi_evidence_status", "ddinter_severity", "model_status"]),
        ("Phase 8 regimen summary", "datasets/regimen/regimen_summary.csv", ["regimen_id", "input_medicine_count", "total_pairs", "major_pairs", "unknown_severity_pairs", "evidence_coverage", "largest_interacting_cluster_drug_count"]),
        ("Phase 9 pair explanations", "datasets/xai/pairwise_explanations.csv", ["drug_a", "drug_b", "ddi_status", "mechanistic_relation", "mechanistic_evidence_level", "shared_targets", "xai_status", "explanation"]),
        ("Phase 9 mechanism evidence", "datasets/xai/mechanistic_evidence.csv", ["regimen_id", "pair_id", "evidence_type", "source_record_id", "target_id", "target_name", "evidence_text"]),
    ]
    for title, rel, cols in appendix_sets:
        path = ROOT / rel
        n, fields, samples = file_stats(path)
        heading(story, styles, title, 2)
        flow_text(story, styles, f"Representative sample — actual repository data, not synthetic example. Rows: {n:,}. File: `{rel}`. Any long displayed field is shortened for page width.", "Smallx")
        available = [c for c in cols if c in fields]
        if samples and available:
            story.append(make_table([[c for c in available]] + [[truncate(r.get(c,""),55) for c in available] for r in samples[:3]], font=5.5))
        else:
            flow_text(story, styles, f"Available columns: {', '.join(fields[:24])}", "Smallx")

    heading(story, styles, "Appendix B. Detailed model results and metrics")
    story.append(make_table([["Split", "Model", "Metric", "Mean", "SD", "Min", "Max"]] + [[r.get("split_strategy",""), r.get("model",""), r.get("metric",""), r.get("mean",""), r.get("std",""), r.get("min",""), r.get("max","")] for r in model_rows], widths=[29*mm, 40*mm, 36*mm, 20*mm, 17*mm, 17*mm, 17*mm], font=5.6))
    heading(story, styles, "Ablation, calibration, feature importance and runtime files", 2)
    flow_text(story, styles, "Full numeric records remain in `phase7_ablation_results.csv`, `phase7_calibration_results.csv`, `phase7_feature_importance.csv`, and `phase7_runtime_results.csv`. They are retained rather than copied wholesale into this PDF; the source records are included in the repository and their row counts are inventory-audited.")

    heading(story, styles, "Appendix C. Final test and regression status")
    if test_rows:
        story.append(make_table([["Test", "Status", "Details"]] + [[r.get("test_id",""), r.get("status",""), truncate(r.get("details",""),170)] for r in test_rows], widths=[65*mm, 20*mm, 89*mm], font=6.2))
    flow_text(story, styles, "Scientific regression assertions compare embedded Phase 8 regimen/pair fields and Phase 9 explanation fields for matching stored cases. Frozen data/build outputs remain unchanged by the API. Any skipped loopback test is a host sandbox restriction, not a scientific result; record it as a limitation and use the direct request-handler test evidence.")

    heading(story, styles, "Appendix D. Identity resolution and unresolved cases")
    unresolved = read_rows("datasets/audit/final_identity_unresolved.csv")
    story.append(make_table([["Mapping", "DDInter name", "DrugBank name", "Reason (excerpt)"]] + [[r.get("mapping_id",""), r.get("ddinter_name",""), r.get("drugbank_name",""), truncate(r.get("reason_unresolved",""),135)] for r in unresolved], widths=[22*mm, 38*mm, 38*mm, 76*mm], font=5.8))
    flow_text(story, styles, "The table retains all 11 unresolved rows from the final Phase 4.1 file. The displayed reason text is excerpted for layout; the full detail and evidence checked remain in the CSV. Unresolved is not the same as rejected or a proven mismatch.")

    heading(story, styles, "Appendix E. Actual terminal result excerpts")
    for title, medicines, text in examples:
        heading(story, styles, f"{title}: {' + '.join(medicines)}", 2)
        story.append(Preformatted(text[:3000], ParagraphStyle("termappendix", fontName="Courier", fontSize=6.8, leading=8.2, backColor=colors.HexColor("#F4F6F7"), borderPadding=5)))

    heading(story, styles, "Appendix F. Final repository audit and cleanup")
    story.append(make_table([["Path", "Action", "Reason"]] + [[truncate(r["path"],48), r["action"], truncate(r["reason"],140)] for r in cleanup], widths=[40*mm, 38*mm, 96*mm], font=5.8))
    flow_text(story, styles, "No files were renamed. Dynamic Phase 8/9 imports and phase audit paths make renaming unnecessary risk. The two zero-byte manifests and obsolete generated dependency directories were removed after repository-wide references and resolved target paths were checked. The root `.venv` was retained as the active project environment.")
    story.append(make_table([["Protected area", "Before/after disposition"]] + [[f"Phase {i}", "Scientific inputs, builders, outputs and reports retained; this dossier pass did not modify them."] for i in range(1, 10)] + [["Phase 10", "Adapter comments/docs and final reports updated; runtime scientific calculations unchanged."]], widths=[38*mm, 136*mm], font=6.8))

    heading(story, styles, "Appendix G. Code-quality audit by module")
    pyrows = [r for r in inventory if r["path"].endswith(".py")]
    quality = []
    for row in pyrows:
        rel = row["path"]
        if rel.startswith("datasets/"):
            purpose = "Frozen scientific builder or reproducibility audit."
            state = "Preserved; comments in source; no methodology edits in final dossier pass."
        elif rel.startswith("app/"):
            purpose = "Phase 10 validation, data loading, service, API, tests or report build."
            state = "Active integration code; logical-block comments/docstrings; frozen regression checks."
        elif rel.startswith("backend/"):
            purpose = "Legacy exploratory backend prototype."
            state = "Historical only; file-level warning added; do not confuse with validated service."
        elif rel == "run_terminal.py":
            purpose = "Interactive terminal wrapper."
            state = "Active; docstrings and workflow comments; uses Phase 10 service."
        elif rel == "run_api.py":
            purpose = "API launcher."
            state = "Active; thin entry point."
        elif rel == "paper_model.py":
            purpose = "Standalone historical model experiment."
            state = "Not integrated; warning added; external dataset and package-install side effects."
        elif rel == "scripts/build_final_dossier.py":
            purpose = "Repository-derived dossier/report generator."
            state = "Reproducible documentation builder; streaming hash/count utilities."
        else:
            purpose, state = "Audit/helper source.", row["disposition"]
        quality.append([rel, purpose, state])
    story.append(make_table([["Python source", "Purpose", "Quality / caution"]] + quality, widths=[55*mm, 53*mm, 66*mm], font=5.3))

    heading(story, styles, "Final conclusion")
    flow_text(story, styles, "GBDIRSS is a reproducible research/engineering prototype that integrates identity review, provenance-aware evidence, leakage-controlled topology benchmarking, regimen-level summaries, deterministic mechanistic evidence, and a lightweight user interface. The strongest defensible research story is methodological discipline and transparent uncertainty, including the weak drug-disjoint result. It should not be presented as a clinically reliable DDI predictor, a patient-harm probability model, or a safety checker.")
    callout(story, styles, "Final status: READY TO FREEZE WITH DOCUMENTED LIMITATIONS — the repository-backed integration and regression checks support a frozen academic prototype, while clinical readiness and unseen-drug generalization remain unestablished.")

    # Multi-build populates page numbers in the contents after the full story is laid out.
    doc = DossierDocTemplate(str(OUT), pagesize=A4, leftMargin=18*mm, rightMargin=18*mm, topMargin=17*mm, bottomMargin=18*mm, title="GBDIRSS Final Technical and Research Dossier", author="GBDIRSS project", subject="Repository-backed final audit")
    doc.multiBuild(story)


def main():
    """Recompute facts, write audit outputs, then build the final PDF artifact."""
    ddstats = count_ddinter()
    test_rows = read_rows("app/test_results.csv")
    inventory = gather_inventory()
    startup, examples, results = build_live_examples()
    build_reports(ddstats, inventory, test_rows, startup)
    build_pdf(ddstats, inventory, test_rows, startup, examples, results)
    # Refresh the complete inventory after the PDF/reports exist; omit its own digest.
    final_inventory = gather_inventory()
    self_row = next((row for row in final_inventory if row["path"] == "reports/final_repository_audit.csv"), None)
    if self_row:
        self_row["sha256"] = "SELF-REFERENTIAL-HASH-OMITTED"
        self_row["bytes"] = ""
    csv_write(REPORTS / "final_repository_audit.csv", final_inventory)
    print(json.dumps({"pdf": str(OUT), "bytes": OUT.stat().st_size, "inventory_files": len(inventory), "ddinter": {k: v for k, v in ddstats.items() if k != "pair_counts"}, "startup_seconds": startup, "tests": test_rows}, default=str, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
