"""Generate the read-only Q1 file map and R1 restructure decision table.

WHY: Provide reproducible inventory evidence before any repository restructuring.
INPUTS: Current Git index, worktree files, and readable repository text.
OUTPUTS: docs/FILE_MAP.md, reports/restructure/file_decisions.csv,
         reports/qa/Q1_static.md, and docs/RESTRUCTURE_PLAN.md.
DEPENDS ON: Python standard library and Git executable.
USED BY: Final QA/restructure review; this script does not change source/data.
SAFETY: Hashes files for audit only; it never renames, archives, or deletes.
"""
from __future__ import annotations

import ast
import csv
import hashlib
import html.parser
import re
import shutil
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache"}
TEXT_SUFFIXES = {".py", ".js", ".mjs", ".html", ".css", ".md", ".txt", ".csv", ".json", ".yml", ".yaml", ".toml", ".ps1", ".bat", ".sh", ".xml", ".ini"}


def git_output(*args: str) -> bytes:
    """Read Git metadata without changing branches or the index."""
    return subprocess.check_output(["git", *args], cwd=ROOT)


def read_inventory():
    """Return visible files, Git states, and a bounded literal-reference corpus."""
    tracked = set(filter(None, git_output("ls-files", "-z").decode().split("\0")))
    statuses = {}
    status_text = git_output("status", "--porcelain=v1", "--untracked-files=all", "-z").decode(errors="replace")
    for item in status_text.split("\0"):
        if len(item) > 3:
            statuses[item[3:]] = item[:2].strip() or "modified"
    files = []
    for path in ROOT.rglob("*"):
        relative = path.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in relative.parts):
            continue
        if path.is_file():
            files.append((relative.as_posix(), path))
    current = {relative: path for relative, path in files}
    corpus = []
    for relative, path in files:
        try:
            if path.suffix.lower() in TEXT_SUFFIXES and path.stat().st_size <= 2_000_000:
                corpus.append((relative, path.read_text(encoding="utf-8-sig", errors="replace").casefold()))
        except OSError:
            pass
    return tracked, statuses, files, current, corpus


def literal_references(relative: str, corpus) -> list[str]:
    """Find obvious path/name mentions; this cannot prove dynamic use absent."""
    basename = Path(relative).name.casefold()
    tokens = [relative.casefold(), relative.replace("/", "\\").casefold()]
    if len(basename) >= 8 and basename not in {"readme.md", "license.txt"}:
        tokens.append(basename)
    return [source for source, text in corpus if source != relative and any(token in text for token in tokens)]


def owner_phase(relative: str) -> str:
    """Infer a coarse owner from the path without claiming scientific ownership."""
    match = re.search(r"phase\s*([0-9]+(?:[._][0-9]+)?)", relative, re.I)
    if match:
        return "Phase " + match.group(1).replace("_", ".")
    prefixes = [("datasets/", "research data"), ("app/", "Phase 10"), ("frontend/", "interface"),
                ("backend/", "legacy backend"), ("scripts/", "tooling"), ("tests/", "tests"),
                ("docs/", "documentation"), ("reports/", "reports"), ("demo/", "demo"), ("output/", "generated output")]
    return next((label for prefix, label in prefixes if relative.casefold().startswith(prefix)), "project support")


def lifecycle(relative: str) -> str:
    """Classify the path as frozen data, active code, legacy, or generated support."""
    low = relative.casefold()
    if low.startswith("backend/") or low in {"paper_model.py", "rebuild.ps1"}:
        return "legacy / historical"
    if low.startswith("datasets/external/"):
        return "external source input"
    if low.startswith(("datasets/audit/", "datasets/identity/", "datasets/integrated/", "datasets/graph/", "datasets/modeling/", "datasets/regimen/", "datasets/xai/", "datasets/ddinter2.0/", "datasets/drugbank/", "datasets/rxnorm/")):
        return "frozen research artifact"
    if low.startswith(("app/", "frontend/", "scripts/", "tests/")) or low in {"run_api.py", "run_web.py", "run_terminal.py"}:
        return "active application/tooling"
    if low.startswith(("output/", "tmp/")):
        return "generated / temporary"
    if low.startswith(("docs/", "reports/", "demo/")) or low in {"readme.md", "changelog.md"}:
        return "documentation / report"
    return "support / inspect"


def proposed_target(relative: str) -> str:
    """Suggest role-based target paths for phase/version names only."""
    overrides = {
        "app/analysis_service_model.py": "app/analysis_service_model.py",
        "app/analysis_service.py": "app/analysis_service_evidence.py",
        "app/api_model.py": "app/api_legacy.py",
        "app/api.py": "app/api.py",
        "app/data_layer_model.py": "app/data_layer_model.py",
        "app/data_layer.py": "app/data_layer.py",
        "pipeline/mechanism/current_rules.py": "pipeline/mechanism/rules.py",
    }
    if relative in overrides:
        return overrides[relative]
    parts = []
    for part in Path(relative).parts:
        if part.casefold() == "phase10":
            part = "app"
        part = re.sub(r"(?i)^phase\d+(?:[._]\d+)?[_-]", "", part)
        part = re.sub(r"(?i)_v2(?=\.[^.]+$)", "", part)
        part = re.sub(r"(?i)_v2$", "", part)
        parts.append(part)
    new = Path(*parts).as_posix()
    if relative.startswith("app/"):
        path = Path(new)
        return (Path("app") / (re.sub(r"(?i)^phase10_", "", path.stem) + path.suffix)).as_posix()
    return new


def decision(relative: str, present: bool):
    """Recommend a review action; never execute the action here."""
    low = relative.casefold()
    suffix = Path(relative).suffix.lower()
    if low.startswith("datasets/external/") and not low.endswith(("sources.md", "source_manifest.csv")):
        return "KEEP", relative, "External source; inspect consumers and confirm C1 before changes.", "High", "C1"
    if low.startswith("datasets/") and any(name in low for name in ("phase6_", "phase7_")):
        return "ARCHIVE", relative, "May support frozen graph/model claims; owner confirmation required (C2).", "High", "C2"
    if "vendor" in low or "license" in low:
        return "KEEP", relative, "Review vendored license before move/removal (C4).", "High", "C4"
    if low.startswith(("tmp/", "output/pdf/rendered/")):
        return "DELETE", relative, "Regenerable temporary/render output; verify references and log in R4.", "Low", ""
    if low in {"paper_model.py", "rebuild.ps1"}:
        return "ARCHIVE", relative, "Outside supported runtime; archive before removal; never execute.", "Medium", ""
    if not present:
        return "KEEP", relative, "Tracked in HEAD but absent in worktree; inspect prior deletion before disposition.", "High", ""
    if re.search(r"phase\d|phase_|_phase|v2", low):
        return "RENAME", proposed_target(relative), "Use role-based path after dry run; update references and prove path-only hashes.", "High" if suffix in {".csv", ".py"} else "Medium", ""
    if low.startswith(("backend/", "data/")):
        return "ARCHIVE", relative, "Legacy path; trace imports, data, and dossier claims before removal.", "Medium", ""
    return "KEEP", relative, "No structural action justified by current evidence.", "Low", ""


def run_static(files):
    """Run no-install syntax and heuristic scans without importing project code."""
    python_files = [path for _, path in files if path.suffix.lower() == ".py"]
    syntax_errors, bare_except, mutable_defaults, unused_imports, no_encoding, duplicate_defs, unused_variables, debug_prints = [], [], [], [], [], [], [], []
    all_top_level_names = defaultdict(list)
    for path in python_files:
        relative = path.relative_to(ROOT).as_posix()
        try:
            source = path.read_text(encoding="utf-8-sig")
            tree = ast.parse(source, filename=relative)
            compile(source, relative, "exec")
        except Exception as error:
            syntax_errors.append(f"{relative}: {type(error).__name__}: {error}")
            continue
        definitions = Counter(node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))
        duplicate_defs.extend(f"{relative}:{name}" for name, count in definitions.items() if count > 1)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                all_top_level_names[node.name].append(relative)
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.type is None:
                bare_except.append(f"{relative}:{node.lineno}")
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for default in node.args.defaults + node.args.kw_defaults:
                    if isinstance(default, (ast.List, ast.Dict, ast.Set)) or (isinstance(default, ast.Call) and isinstance(default.func, ast.Name) and default.func.id in {"list", "dict", "set"}):
                        mutable_defaults.append(f"{relative}:{node.lineno}:{node.name}")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open" and not any(key.arg == "encoding" for key in node.keywords):
                no_encoding.append(f"{relative}:{node.lineno}")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
                debug_prints.append(f"{relative}:{node.lineno}")
        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.extend((alias.asname or alias.name.split(".")[0], node.lineno) for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.extend((alias.asname or alias.name, node.lineno) for alias in node.names if alias.name != "*")
        loaded = Counter(node.id for node in ast.walk(tree) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load))
        stored = Counter(node.id for node in ast.walk(tree) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store))
        unused_variables.extend(f"{relative}:{name}" for name in stored if name not in loaded and not name.startswith("_") and name not in {"self", "cls"})
        unused_imports.extend(f"{relative}:{line}:{name}" for name, line in imports if loaded[name] == 0 and name != "annotations")
    node = shutil.which("node") or shutil.which("node.exe")
    js_files = [path for _, path in files if path.suffix.lower() in {".js", ".mjs"} and "vendor" not in path.parts]
    js_errors = []
    if node:
        for path in js_files:
            result = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
            if result.returncode:
                js_errors.append(f"{path.relative_to(ROOT)}: {result.stderr.strip()}")
    class HTMLCheck(html.parser.HTMLParser):
        pass
    html_errors = []
    for _, path in files:
        if path.suffix.lower() == ".html":
            try:
                HTMLCheck().feed(path.read_text(encoding="utf-8-sig"))
            except Exception as error:
                html_errors.append(f"{path.relative_to(ROOT)}: {error}")
    repeated_names = {name: paths for name, paths in all_top_level_names.items() if len(paths) > 1}
    return python_files, syntax_errors, bare_except, mutable_defaults, unused_imports, no_encoding, duplicate_defs, unused_variables, debug_prints, repeated_names, node, js_files, js_errors, html_errors


def main():
    """Write Q1/R1 reports and print exact scan counts."""
    tracked, statuses, files, current, corpus = read_inventory()
    records, hash_groups = [], defaultdict(list)
    for relative in sorted(set(current) | tracked):
        path = current.get(relative)
        present = path is not None
        if present:
            content = path.read_bytes()
            has_git_blob = True
        else:
            result = subprocess.run(["git", "show", f"HEAD:{relative}"], cwd=ROOT, capture_output=True)
            content = result.stdout if result.returncode == 0 else b""
            has_git_blob = result.returncode == 0
        digest = hashlib.sha256(content).hexdigest() if has_git_blob else ""
        if digest:
            hash_groups[digest].append(relative)
        references = literal_references(relative, corpus)
        action, target, reason, risk, confirm = decision(relative, present)
        state = "untracked" if relative not in tracked else ("deleted in worktree" if not present else statuses.get(relative, "tracked clean"))
        records.append({"path": relative, "proposed_path": target, "decision": action, "reason": reason, "risk": risk,
                        "confirm_item": confirm, "git_status": state, "size_bytes": len(content) if has_git_blob else "",
                        "sha256": digest, "duplicate_group": "", "owner_phase": owner_phase(relative), "lifecycle": lifecycle(relative), "reference_count": len(references),
                        "references": "; ".join(references[:25]) if references else "none found by literal scan",
                        "state": "present" if present else "missing in worktree"})
    duplicates = {digest: paths for digest, paths in hash_groups.items() if len(paths) > 1}
    present_duplicate_groups = {digest: paths for digest, paths in duplicates.items() if all(path in current for path in paths)}
    empty_deleted = [row["path"] for row in records if row["git_status"] == "deleted in worktree" and row["size_bytes"] == 0]
    for record in records:
        group = hash_groups.get(record["sha256"], [])
        if len(group) > 1:
            record["duplicate_group"] = " | ".join(group)
    proposed_targets = Counter(record["proposed_path"] for record in records if record["decision"] == "RENAME")
    for record in records:
        target = record["proposed_path"]
        if record["decision"] == "RENAME" and (proposed_targets[target] > 1 or (target in current and target != record["path"])):
            record["reason"] += " Proposed target collision; resolve in temp-copy plan before renaming."
            record["risk"] = "High"
    for directory in ("docs", "reports/qa", "reports/restructure"):
        (ROOT / directory).mkdir(parents=True, exist_ok=True)
    with (ROOT / "reports/restructure/file_decisions.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)
    tracked_rows = [row for row in records if row["path"] in tracked]
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    lines = ["# Repository file map", "", f"Generated read-only on 2026-10-09; Git HEAD `{head}`. Every Git-tracked file is listed. Hashes describe current content or HEAD blobs for missing files.", "",
             f"- Tracked file paths: {len(tracked)}", f"- Visible files: {len(files)}",
             f"- Tracked files missing from worktree: {sum(row['git_status'] == 'deleted in worktree' for row in records)}",
             f"- Visible untracked files: {sum(row['git_status'] == 'untracked' for row in records)}",
             f"- Visible zero-byte files: {sum(path.stat().st_size == 0 for _, path in files)}",
             f"- Exact SHA-256 duplicate groups: {len(duplicates)} ({len(present_duplicate_groups)} groups among present files; {len(empty_deleted)} deleted tracked placeholders are empty in HEAD)", "",
             "Literal reference search scans readable text files up to 2 MB for path/filename tokens. Dynamic references can be missed; no match is not proof of no use.", "",
             "| Tracked path | Git state | Size | SHA-256 | Owner | Lifecycle | Literal reference files |", "|---|---|---:|---|---|---|---|"]
    for row in tracked_rows:
        lines.append(f"| `{row['path']}` | {row['git_status']} | {row['size_bytes']} B | `{row['sha256']}` | {row['owner_phase']} | {row['lifecycle']} | {row['references'].replace('|', '\\|')} |")
    lines += ["", "## Release state", "", f"The worktree has {sum(row['git_status'] == 'untracked' for row in records)} visible untracked files and {sum(row['git_status'] == 'deleted in worktree' for row in records)} tracked files missing. Most active system content is untracked. Do not reset/clean; this is not a clean release snapshot.", ""]
    (ROOT / "docs/FILE_MAP.md").write_text("\n".join(lines), encoding="utf-8")
    static = run_static(files)
    python_files, py_errors, bare, mutable, unused, no_encoding, duplicate_defs, unused_variables, debug_prints, repeated_names, node, js_files, js_errors, html_errors = static
    linters = {name: shutil.which(name) for name in ("ruff", "flake8", "pylint", "eslint")}
    csv_bom, csv_errors = [], []
    for _, path in files:
        if path.suffix.lower() != ".csv" or path.stat().st_size == 0:
            continue
        try:
            with path.open("rb") as stream:
                if stream.read(3) == b"\xef\xbb\xbf":
                    csv_bom.append(path.relative_to(ROOT).as_posix())
            if path.stat().st_size <= 2_000_000:
                with path.open("r", encoding="utf-8-sig", newline="") as stream:
                    stream.readline()
        except (UnicodeDecodeError, OSError) as error:
            csv_errors.append(f"{path.relative_to(ROOT)}: {error}")
    scan_patterns = {
        "TODO/FIXME/XXX": re.compile(r"\b(?:TODO|FIXME|XXX)\b", re.I),
        "absolute Windows path": re.compile(r"(?i)(?:[A-Z]:\\Users\\|OneDrive\\Desktop\\GBDIRSS)"),
        "credential-like literal": re.compile(r"(?i)\b(?:sk-[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16})\b"),
        "forbidden wording candidate": re.compile(r"(?i)\b(?:safe|possibly safe|no risk|zero risk|100% safe)\b"),
    }
    scan_counts = {label: sum(len(pattern.findall(text)) for _, text in corpus) for label, pattern in scan_patterns.items()}
    product_text = [(relative, text) for relative, text in corpus if relative.startswith(("app/", "frontend/")) or relative == "run_terminal.py"]
    product_wording = [(relative, len(scan_patterns["forbidden wording candidate"].findall(text))) for relative, text in product_text if scan_patterns["forbidden wording candidate"].search(text)]
    q = ["# Q1 static inventory and analysis", "", "Date: 2026-10-09", "", "## Scope", "",
         "Read-only scan; no installs, network access, or source/data changes. Python was parsed/compiled in memory, JavaScript checked with Node, and HTML parsed with Python stdlib.", "", "## Results", "",
         f"- Python files: {len(python_files)}; syntax errors: {len(py_errors)}.", f"- JavaScript files checked: {len(js_files) if node else 0}; syntax errors: {len(js_errors)}; Node: {node or 'NOT RUN'}.",
         f"- HTML parse errors: {len(html_errors)}.", f"- Bare except candidates: {len(bare)}; mutable-default candidates: {len(mutable)}; duplicate top-level names within file: {len(duplicate_defs)}; same top-level name across files: {len(repeated_names)}; AST unused-import candidates: {len(unused)}; unused-variable candidates: {len(unused_variables)}; open() without encoding: {len(no_encoding)}; print() calls: {len(debug_prints)}.",
         f"- CSV decode errors in checked files: {len(csv_errors)}; UTF-8 BOM files: {len(csv_bom)}.",
         "- Text scan counts: " + "; ".join(f"{label}={count}" for label, count in scan_counts.items()) + f". Product/UI files with wording candidates: {len(product_wording)}; inspect in context.",
         "- Linters: " + ", ".join(f"{name}={'available' if location else 'NOT RUN (not installed)'}" for name, location in linters.items()),
         "- Exact-hash duplicate groups: " + ("; ".join(", ".join(paths) for paths in duplicates.values()) if duplicates else "none"),
         f"- Present-file duplicate groups: {len(present_duplicate_groups)}; empty tracked blobs already absent in worktree: {len(empty_deleted)}.",
         f"- Git state: {sum(row['git_status'] == 'untracked' for row in records)} untracked visible files; {sum(row['git_status'] == 'deleted in worktree' for row in records)} tracked paths absent.", "", "## Findings", "",
         f"- **S2 — Release state:** most active app/research artifacts are untracked; tracked deletions are pending in the worktree. Preserve current files; no reset/clean operation.",
         "- **S3 — Exact duplicate candidates:** " + ("; ".join(", ".join(paths) for paths in duplicates.values()) if duplicates else "none by SHA-256."), "",
         "## NOT RUN / limitations", "", "- Linters run only if already installed; availability is listed above. AST results are heuristic.",
         "- Literal references cannot prove dynamically constructed paths absent. Duplicate files require consumer/provenance review.",
         "- Runtime/API, browser, accessibility, concurrency, memory growth, clean-copy portability, network verification, and scientific/clinical judgment are NOT RUN at Q1.",
         "- Q2 comment/header audit has not started. No existing application source or data file was changed; one inventory-generation script was added.", ""]
    if csv_errors:
        q.insert(q.index("## NOT RUN / limitations"), "- **CSV encoding errors:** " + "; ".join(csv_errors[:20]))
    if csv_bom:
        q.insert(q.index("## NOT RUN / limitations"), "- **CSV BOM candidates:** " + "; ".join(csv_bom[:20]))
    q.append("## Scan details")
    for label, pattern in scan_patterns.items():
        matches = [(relative, len(pattern.findall(text))) for relative, text in corpus if pattern.search(text)]
        q.append(f"### {label}")
        q.extend(f"- `{relative}` ({count} hit(s))" for relative, count in matches[:20])
        if len(matches) > 20:
            q.append(f"- {len(matches) - 20} additional matching files not expanded.")
    q.append("### Product/UI wording candidates")
    q.extend(f"- `{relative}` ({count} hit(s); inspect context)" for relative, count in product_wording[:30])
    if not product_wording:
        q.append("- None found.")
    for label, values in (("AST unused-import candidates", unused), ("AST unused-variable candidates", unused_variables),
                          ("open() without encoding", no_encoding), ("print() calls to classify", debug_prints),
                          ("Repeated top-level names across modules", [f"{name}: {', '.join(paths)}" for name, paths in repeated_names.items()])):
        q.append(f"### {label}")
        q.extend(f"- `{value}`" for value in values[:25])
        if len(values) > 25:
            q.append(f"- {len(values) - 25} additional candidates omitted.")
        if not values:
            q.append("- None found.")
    q.append("")
    (ROOT / "reports/qa/Q1_static.md").write_text("\n".join(q), encoding="utf-8")
    plan = ["# Restructure plan — R1 (read-only)", "", "Generated 2026-10-09. No backup, branch, rename, merge, archive, deletion, or code/data change was performed.", "",
            "## Summary", "", f"- {len(tracked)} tracked paths; {len(files)} visible files; {sum(row['git_status'] == 'untracked' for row in records)} visible untracked; {sum(row['git_status'] == 'deleted in worktree' for row in records)} tracked files missing; {len(present_duplicate_groups)} present-file duplicate groups and {len(empty_deleted)} empty tracked placeholders already absent.",
            "- Proposed targets for phase/version names appear in `reports/restructure/file_decisions.csv`; all are advisory until dry-run and content-hash verification.",
            "- Preserve Phase 1–9 data values, identifiers, methodology, model outputs, and claim-support tables byte-for-byte.",
            "- Keep the earlier model-support API separate from the evidence-first browser service; their contracts and outputs differ. Keep frozen Phase 9 XAI separate from v2 mechanism rules. Do not merge tests into source.",
            "- Current Git state is not a release snapshot. Avoid destructive Git commands.", "", "## Confirm-list items", "",
            "- C1: inspect consumers of `datasets/external/`; do not remove or relocate raw FDA/RxNorm assets before confirming their build/test dependencies.",
            "- C2: confirm handling of `datasets/modeling/phase7_test_predictions.csv` (~195 MB), `datasets/graph/phase6_prediction_dataset.csv` (~145 MB), and other Phase 6/7 claim-supporting artifacts. No archive/removal before confirmation. Proposed outside-repo archive: `C:/Users/Arshadali/OneDrive/Desktop/Project Documentation/GBDIRSS_archive/`, with a SHA-256 index.",
            "- C4: review `frontend/vendor/` licensing before relocation/removal.", "", "## A3 cleanup candidates", "",
            "- `tmp/` and `output/pdf/rendered/`: regenerable; verify references and include in deletion log after backup.",
            "- `paper_model.py` and `rebuild.ps1`: outside supported runtime; archive before removal and never execute.",
            "- Exact duplicate data rows in the decisions CSV are candidates only after hash equality and consumer review.",
            "- Keep legacy `backend/` and `data/` until consumers and dossier lineage are understood.", "", "## Proposed structure", "",
            "```text", "run_api.py / run_terminal.py", "app/                 validation, identity, evidence, analysis, response, API", "frontend/            static interface and licensed local assets", "pipeline/identity/   identity builders and crosswalk", "pipeline/evidence/   source manifests and evidence build", "pipeline/graph/      frozen graph pipeline", "pipeline/benchmark/  frozen model/evaluation artifacts", "pipeline/regimen/    regimen engine and aggregates", "pipeline/mechanism/  frozen XAI + separate current rules", "data/sources/        source inputs, licenses, provenance", "data/derived/        canonical/derived tables", "research/            claim-support summaries (C2 confirmation first)", "tests/ docs/ reports/ (generated PDFs inside reports/) demo/ scripts/", "```", "", "Proposed top-level layout uses ten folders; generated PDF output would move under `reports/` only after path references are safely updated.", "", "## Gate", "", "R1 inventory and plan are written. Stop here per the pasted add-on; R2 requires your explicit `go` before backup, branch, temporary-copy, or restructuring work.", ""]
    (ROOT / "docs/RESTRUCTURE_PLAN.md").write_text("\n".join(plan), encoding="utf-8")
    print({"tracked": len(tracked), "visible_files": len(files), "untracked": sum(row['git_status'] == 'untracked' for row in records),
           "tracked_missing": sum(row['git_status'] == 'deleted in worktree' for row in records), "python_files": len(python_files),
           "python_errors": py_errors, "node": node, "javascript_errors": js_errors, "html_errors": html_errors,
           "duplicate_groups": duplicates, "visible_zero_byte": sum(path.stat().st_size == 0 for _, path in files)})


if __name__ == "__main__":
    main()
