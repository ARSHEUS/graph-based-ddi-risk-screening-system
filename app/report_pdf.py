"""Build a compact, printable evidence report from the existing GBDIRSS response."""
from __future__ import annotations

import math
import textwrap
import unicodedata


PAGE_W, PAGE_H = 595, 842
LEFT, RIGHT, TOP, BOTTOM = 44, 551, 790, 48
INK = (0.13, 0.17, 0.15)
MUTED = (0.35, 0.41, 0.37)
GREEN = (0.08, 0.29, 0.23)
PALE = (0.91, 0.96, 0.92)
LINE = (0.82, 0.87, 0.83)
COLORS = {
    "Major": (0.82, 0.20, 0.18),
    "Moderate": (0.93, 0.42, 0.09),
    "Minor": (0.95, 0.75, 0.05),
    "Unknown": (0.47, 0.50, 0.49),
    "Source": (0.40, 0.30, 0.57),
}


def _plain(value) -> str:
    """Normalize arbitrary source text to printable ASCII for built-in PDF fonts."""
    return unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii").replace("\r", " ").replace("\n", " ").strip()


def _escape(value) -> str:
    """Escape PDF text delimiters."""
    return _plain(value).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


class _Report:
    """Flow-layout report canvas with explicit page-break and spacing control."""

    def __init__(self, analysis: dict):
        self.analysis = analysis
        self.pages: list[list[str]] = []
        self.y = 0
        self.new_page()

    def new_page(self):
        """Start a page with the same quiet, printable header."""
        self.pages.append([])
        self.y = TOP
        self.text(LEFT, 814, "GBDIRSS  /  REGIMEN EVIDENCE REPORT", 8, GREEN, True)
        self.line(LEFT, 804, RIGHT, 804, LINE, 0.8)

    def ensure(self, height: float):
        """Avoid placing content in the footer or outside the page."""
        if self.y - height < BOTTOM + 20:
            self.new_page()

    def text(self, x, y, value, size=8.5, color=INK, bold=False):
        """Draw one escaped text run."""
        r, g, b = color
        font = "F2" if bold else "F1"
        self.pages[-1].append(
            f"BT /{font} {size:.1f} Tf {r:.3f} {g:.3f} {b:.3f} rg 1 0 0 1 {x:.1f} {y:.1f} Tm ({_escape(value)}) Tj ET"
        )

    def line(self, x1, y1, x2, y2, color=LINE, width=0.7, dashed=False):
        """Draw a straight solid or dashed line."""
        r, g, b = color
        dash = "[3 2] 0 d" if dashed else "[] 0 d"
        self.pages[-1].append(
            f"{r:.3f} {g:.3f} {b:.3f} RG {width:.2f} w {dash} {x1:.1f} {y1:.1f} m {x2:.1f} {y2:.1f} l S [] 0 d"
        )

    def rect(self, x, y, width, height, fill, stroke=None, line_width=0.7):
        """Draw a filled box with an optional outline."""
        r, g, b = fill
        self.pages[-1].append(f"{r:.3f} {g:.3f} {b:.3f} rg {x:.1f} {y:.1f} {width:.1f} {height:.1f} re f")
        if stroke:
            sr, sg, sb = stroke
            self.pages[-1].append(f"{sr:.3f} {sg:.3f} {sb:.3f} RG {line_width:.2f} w {x:.1f} {y:.1f} {width:.1f} {height:.1f} re S")

    def paragraph(self, value, size=8.2, width=500, x=LEFT, leading=None, color=INK, bold=False, bullet=False):
        """Wrap a paragraph to the available column and paginate line by line."""
        clean = _plain(value)
        if not clean:
            return
        leading = leading or size + 3
        max_chars = max(18, int(width / (size * 0.52)))
        rows = textwrap.wrap(clean, width=max_chars, break_long_words=True, break_on_hyphens=False) or [""]
        for index, row in enumerate(rows):
            self.ensure(leading)
            prefix = "- " if bullet and index == 0 else ("  " if bullet else "")
            self.text(x, self.y, prefix + row, size, color, bold)
            self.y -= leading
        self.y -= 2

    def section(self, label):
        """Add a readable section title and divider."""
        self.ensure(30)
        self.y -= 3
        self.text(LEFT, self.y, _plain(label).upper(), 9, GREEN, True)
        self.y -= 8
        self.line(LEFT, self.y, RIGHT, self.y, LINE, 0.6)
        self.y -= 15

    def panel_title(self, x, y, value):
        """Draw a compact title inside a visual card."""
        self.text(x, y, value, 8.2, GREEN, True)

    def metric_cards(self, cards):
        """Show four high-level counts in consistent summary cards."""
        gap = 8
        card_w = (RIGHT - LEFT - gap * 3) / 4
        y = self.y - 47
        for index, (label, value, color) in enumerate(cards):
            x = LEFT + index * (card_w + gap)
            self.rect(x, y, card_w, 43, (0.975, 0.985, 0.978), LINE)
            self.text(x + 8, y + 27, str(value), 13, color, True)
            self.text(x + 8, y + 11, label, 6.7, MUTED)
        self.y = y - 13

    def severity_card(self, x, y, width, height, severity):
        """Render severity as a labeled category bar, never as a risk gauge."""
        self.rect(x, y, width, height, (1, 1, 1), LINE)
        self.panel_title(x + 10, y + height - 17, "HIGHEST RECORDED DDINTER SEVERITY")
        bar_x, bar_y = x + 10, y + 29
        bar_w, gap, bar_h = width - 20, 2, 14
        if severity in ("Major", "Moderate", "Minor"):
            segment_w = (bar_w - gap * 2) / 3
            for i, name in enumerate(("Minor", "Moderate", "Major")):
                sx = bar_x + i * (segment_w + gap)
                self.rect(sx, bar_y, segment_w, bar_h, COLORS[name])
                self.text(sx + segment_w / 2 - len(name) * 1.65, bar_y + 3.5, name, 7.0, INK, True)
            self.text(x + 10, y + 10, f"{severity} recorded in DDInter; not a patient-risk score.", 6.9, MUTED)
        else:
            self.rect(bar_x, bar_y, bar_w, bar_h, (0.70, 0.73, 0.71))
            self.text(bar_x + 7, bar_y + 3.5, "No known DDInter severity available", 7.0, (0.18, 0.20, 0.19), True)
            self.text(x + 10, y + 10, "No patient risk level is inferred.", 6.9, MUTED)

    def network_card(self, x, y, width, height, pairs, resolution):
        """Draw a small, uncluttered regimen graph using only recorded pair evidence."""
        self.rect(x, y, width, height, (1, 1, 1), LINE)
        self.panel_title(x + 10, y + height - 17, "REGIMEN EVIDENCE NETWORK")
        resolved = resolution.get("resolved_medicines", [])
        unresolved = resolution.get("unresolved_medicines", [])
        names = {}
        for item in resolved:
            key = item.get("input", "")
            if key:
                names[key] = "resolved"
        for item in unresolved:
            key = item.get("input", "")
            if key:
                names[key] = "unresolved"
        if not names:
            for pair in pairs:
                for key in pair.get("pair", []):
                    names.setdefault(key, "unknown")
        ordered = sorted(names, key=lambda key: (key.casefold(), key))
        cx, cy = x + width / 2, y + 53
        if not ordered:
            self.text(x + 12, y + 62, "No medicine nodes are available.", 7.1, MUTED)
            return
        radius_x = min(64, width * 0.32)
        radius_y = 18
        positions = {}
        for index, name in enumerate(ordered):
            angle = -math.pi / 2 + 2 * math.pi * index / len(ordered)
            positions[name] = (cx + math.cos(angle) * radius_x, cy + math.sin(angle) * radius_y)
        eligible = {"DOCUMENTED", "DOCUMENTED_SEVERITY_UNKNOWN", "SOURCE_REPORTED_ONLY", "MECHANISM_FLAGGED"}
        for pair in pairs:
            if pair.get("verdict") not in eligible:
                continue
            a, b = pair.get("pair", ["", ""])
            if a not in positions or b not in positions:
                continue
            severity = pair.get("severity") or "Unknown"
            color = COLORS.get(severity, COLORS["Source"] if pair.get("verdict") == "SOURCE_REPORTED_ONLY" else COLORS["Unknown"])
            self.line(*positions[a], *positions[b], color, 0.9, pair.get("verdict") == "MECHANISM_FLAGGED")
        for name in ordered:
            px, py = positions[name]
            box_w, box_h = min(60, width * 0.31), 17
            is_resolved = names[name] == "resolved"
            fill = PALE if is_resolved else (0.95, 0.96, 0.96)
            border = (0.29, 0.53, 0.40) if is_resolved else COLORS["Unknown"]
            self.rect(px - box_w / 2, py - box_h / 2, box_w, box_h, fill, border)
            label = _plain(name)
            if len(label) > 14:
                label = label[:12] + ".."
            self.text(px - len(label) * 1.45, py - 2.0, label, 5.8, GREEN, True)
        self.text(x + 10, y + 8, "Colored line = recorded pair evidence; no line does not mean safe.", 6.4, MUTED)

    def pair_block(self, pair):
        """Print one pair as a readable block with source and mechanism traceability."""
        names = " + ".join(pair.get("pair", [])) or "Medicine pair"
        verdict = pair.get("verdict", "STATUS_UNKNOWN").replace("_", " ")
        severity = pair.get("severity") or "Severity unknown"
        self.ensure(42)
        self.y -= 12
        self.paragraph(names, 8.4, width=RIGHT - LEFT - 4, x=LEFT + 2, leading=10, color=GREEN, bold=True)
        self.paragraph(f"{verdict}  |  {severity}", 7.0, width=RIGHT - LEFT - 4, x=LEFT + 2,
                       leading=8.5, color=COLORS.get(pair.get("severity") or "Unknown", MUTED), bold=True)
        self.paragraph(pair.get("summary", "No explanatory summary was supplied."), 7.3, width=RIGHT - LEFT - 4, x=LEFT + 2, leading=9.5)
        for source in pair.get("sources", []):
            source_id = str(source.get("source_id") or "")
            if source_id.startswith("DDINTER"):
                source_name = "DDInter 2.0"
            elif source_id.startswith("DRUGBANK"):
                source_name = "DrugBank"
            elif source_id.startswith("FDA"):
                source_name = "FDA CYP examples"
            else:
                source_name = source_id or "Evidence source"
            bits = [source_name]
            if source.get("severity"):
                bits.append("Severity: " + source["severity"])
            if source.get("evidence_note"):
                bits.append(source["evidence_note"])
            if source.get("evidence_level"):
                bits.append("Evidence level " + str(source["evidence_level"]))
            self.paragraph("Source: " + " | ".join(filter(None, map(_plain, bits))), 6.9, width=RIGHT - LEFT - 15, x=LEFT + 10, leading=8.8, color=MUTED, bullet=True)
        for rule in pair.get("mechanism_chain") or []:
            context = f"{rule.get('rule_id', '')} | {rule.get('rule_type', '')} | {rule.get('direction', '')}. {rule.get('summary', '')}"
            self.paragraph("Mechanism context: " + context, 7.1, width=RIGHT - LEFT - 15, x=LEFT + 10, leading=9, bullet=True)
            for step in rule.get("mechanism_chain", []):
                details = [step.get("drug_name") or step.get("drug_id"), step.get("role"), step.get("entity"),
                           step.get("source_id"), step.get("source_record_id"), step.get("evidence_level"), step.get("source_text")]
                self.paragraph("Evidence: " + " | ".join(filter(None, map(_plain, details))), 6.7,
                               width=RIGHT - LEFT - 25, x=LEFT + 20, leading=8.4, color=MUTED)
        self.y -= 7
        self.line(LEFT, self.y, RIGHT, self.y, (0.90, 0.92, 0.91), 0.5)
        self.y -= 11

    def build(self) -> bytes:
        """Lay out the complete report in a compact, page-safe reading order."""
        analysis = self.analysis
        resolution = analysis.get("input_resolution") or {}
        regimen = analysis.get("regimen") or {}
        pairs = analysis.get("pairs") or []
        self.text(LEFT, 777, "GBDIRSS Regimen Evidence Report", 21, GREEN, True)
        self.text(LEFT, 759, "A concise, source-traceable summary of the submitted medicine regimen.", 8.2, MUTED)
        timestamp = _plain(analysis.get("generated_at_utc", "Generated for this local analysis"))
        self.text(LEFT, 744, f"Generated (UTC): {timestamp}", 7.2, MUTED)
        self.rect(LEFT, 703, RIGHT - LEFT, 27, (0.95, 0.97, 0.94), LINE)
        self.text(LEFT + 10, 713, "RESEARCH PROTOTYPE - NOT MEDICAL ADVICE OR A CLINICAL RISK ESTIMATE", 8, GREEN, True)
        self.y = 690

        self.section("Regimen summary")
        medicines = resolution.get("resolved_medicines", [])
        submitted = resolution.get("original_inputs", [])
        resolved_labels = [item.get("resolved_name") or item.get("input") for item in medicines]
        unresolved_labels = [item.get("input") for item in resolution.get("unresolved_medicines", [])]
        duplicate_rows = resolution.get("duplicate_inputs") or []
        if resolved_labels:
            self.paragraph("Resolved medicines: " + ", ".join(filter(None, resolved_labels)), 8, width=RIGHT - LEFT)
        if unresolved_labels:
            self.paragraph("Unresolved inputs: " + ", ".join(filter(None, unresolved_labels)), 8, width=RIGHT - LEFT)
        if duplicate_rows:
            values = [row.get("input", "") for row in duplicate_rows if isinstance(row, dict)]
            self.paragraph("Duplicate canonical identities: " + (", ".join(filter(None, values)) or str(len(duplicate_rows))), 8, width=RIGHT - LEFT)
        if not resolved_labels and not unresolved_labels:
            self.paragraph("Submitted medicines: " + ", ".join(submitted), 8, width=RIGHT - LEFT)
        self.y -= 2

        verdicts = regimen.get("verdict_counts") or {}
        cards = [
            ("Pairs reviewed", regimen.get("total_pairs", len(pairs)), GREEN),
            ("Evidence linked", regimen.get("observed_interaction_pairs", verdicts.get("DOCUMENTED", 0) + verdicts.get("DOCUMENTED_SEVERITY_UNKNOWN", 0)), GREEN),
            ("No source record", regimen.get("no_recorded_evidence_pairs", verdicts.get("NO_RECORD_FOUND", 0)), MUTED),
            ("Severity unknown", regimen.get("unknown_count", regimen.get("unknown_severity_pairs", 0)), MUTED),
        ]
        self.metric_cards(cards)

        panel_y = self.y - 126
        panel_h = 116
        col_gap = 10
        col_w = (RIGHT - LEFT - col_gap) / 2
        self.severity_card(LEFT, panel_y, col_w, panel_h, regimen.get("highest_observed_severity"))
        self.network_card(LEFT + col_w + col_gap, panel_y, col_w, panel_h, pairs, resolution)
        self.y = panel_y - 17

        self.section("Pair-by-pair evidence")
        if pairs:
            for pair in pairs:
                self.pair_block(pair)
        else:
            self.paragraph("No pair result was generated because fewer than two unique canonical identities remained.", 8)

        self.section("Evidence sources")
        self.paragraph("RxNorm / National Library of Medicine supports medicine identity; DDInter 2.0 supplies recorded pair evidence and severity; DrugBank contributes supplementary interaction evidence where available; FDA CYP examples supply selected enzyme context. Coverage varies by pair; these sources do not constitute clinical validation.", 7.4, width=RIGHT - LEFT, leading=9.6)

        if analysis.get("limitations"):
            self.section("Limitations and important notes")
            for limitation in analysis["limitations"]:
                self.paragraph(limitation, 7.4, width=RIGHT - LEFT - 8, x=LEFT + 8, leading=9.6, bullet=True)
        self.paragraph("A missing source match does not establish the absence of an interaction or prove that a regimen is safe. This report is not clinical advice.", 7.4, width=RIGHT - LEFT, leading=9.6, bold=True)
        return _serialize_pdf(self.pages)


def _serialize_pdf(pages: list[list[str]]) -> bytes:
    """Write page drawing operations into a minimal PDF 1.4 document."""
    objects: list[bytes] = [b""]
    page_refs = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
    for index, commands in enumerate(pages, 1):
        content_id = 5 + (index - 1) * 2
        page_id = content_id + 1
        page_refs.append(f"{page_id} 0 R")
        commands = list(commands)
        commands.append("0.45 0.50 0.47 RG 0.5 w 44 37 m 551 37 l S")
        commands.append("BT /F1 7 Tf 0.34 0.39 0.36 rg 1 0 0 1 44 24 Tm (GBDIRSS research prototype - not medical advice) Tj ET")
        commands.append(f"BT /F1 7 Tf 0.34 0.39 0.36 rg 1 0 0 1 515 24 Tm (Page {index} of {len(pages)}) Tj ET")
        stream = ("\n".join(commands) + "\n").encode("ascii", "replace")
        objects.append(b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"endstream")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {content_id} 0 R >>".encode("ascii"))
    objects[2] = f"<< /Type /Pages /Kids [{' '.join(page_refs)}] /Count {len(pages)} >>".encode("ascii")
    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for obj_id, body in enumerate(objects[1:], 1):
        offsets.append(len(output))
        output.extend(f"{obj_id} 0 obj\n".encode("ascii"))
        output.extend(body)
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects)}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(f"trailer\n<< /Size {len(objects)} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii"))
    return bytes(output)


def build_report_pdf(analysis: dict) -> bytes:
    """Return the formatted printable report for one structured GBDIRSS result."""
    return _Report(analysis).build()
