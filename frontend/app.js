// Import the DOM-free result helpers used by the interface.
import { sortPairs, graphEdge, gaugeState, errorMessage } from "/ui_logic.mjs";

// Cache the small set of page elements used by the local interface.
const $ = (selector) => document.querySelector(selector);
const form = $("#medicine-form");
const input = $("#medicine-input");
const chips = $("#medicine-chips");
const suggestions = $("#suggestions");
const error = $("#input-error");
const status = $("#request-status");
const medicines = [];
const HISTORY_KEY = "gbdirss.recent-analyses.v1";
const HISTORY_LIMIT = 10;
let analysisHistory = loadHistory();
let suggestionRows = [];
let activeSuggestionIndex = -1;
let debounceId;
let cy;
let currentAnalysis;

// Keep the medicine count and action states synchronized after each edit.
function renderChips() {
  chips.replaceChildren();
  medicines.forEach((name, index) => {
    const item = document.createElement("li");
    item.className = "medicine-chip";
    const label = document.createElement("span");
    label.textContent = name;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.setAttribute("aria-label", `Remove ${name}`);
    remove.textContent = "×";
    remove.addEventListener("click", () => { medicines.splice(index, 1); renderChips(); });
    item.append(label, remove);
    chips.append(item);
  });
  $("#count-label").textContent = `${medicines.length} / 5 added`;
  $("#analyze-button").disabled = medicines.length < 2 || medicines.length > 5;
  $("#add-button").disabled = medicines.length >= 5;
}

// Read only the bounded browser-local history and ignore malformed stored data.
function loadHistory() {
  try {
    const stored = JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]");
    return Array.isArray(stored) ? stored.filter((item) => item && Array.isArray(item.medicines) && item.response).slice(0, HISTORY_LIMIT) : [];
  } catch { return []; }
}

// Save no more than ten complete local results so a prior check can be reopened exactly.
function saveHistory() {
  try { localStorage.setItem(HISTORY_KEY, JSON.stringify(analysisHistory.slice(0, HISTORY_LIMIT))); return true; }
  catch { return false; }
}

// Summarize a stored response without converting missing evidence into a negative claim.
function historySummary(record) {
  const response = record.response;
  const duplicate = response.error?.code === "DUPLICATE_CANONICAL_DRUG";
  const unresolved = response.input_resolution?.unresolved_medicines?.length || 0;
  if (duplicate) return "Duplicate canonical medicine detected";
  if (unresolved) return `${unresolved} unresolved name${unresolved === 1 ? "" : "s"}`;
  const counts = response.regimen?.verdict_counts || {};
  const documented = counts.DOCUMENTED || 0;
  const unknown = counts.DOCUMENTED_SEVERITY_UNKNOWN || 0;
  const sourceOnly = counts.SOURCE_REPORTED_ONLY || 0;
  const mechanism = counts.MECHANISM_FLAGGED || 0;
  const pairCount = response.pairs?.length || 0;
  return `${pairCount} pair${pairCount === 1 ? "" : "s"} reviewed · ${documented + unknown + sourceOnly + mechanism} evidence-linked`;
}

// Render the rolling ten-check history with an explicit view and per-record remove action.
function renderHistory() {
  const list = $("#history-list");
  list.replaceChildren();
  $("#history-count").textContent = `${analysisHistory.length} / ${HISTORY_LIMIT} saved`;
  $("#history-empty").hidden = analysisHistory.length > 0;
  analysisHistory.forEach((record, index) => {
    const item = document.createElement("li");
    item.className = "history-item";
    const description = document.createElement("div");
    description.className = "history-description";
    const names = document.createElement("strong");
    names.textContent = record.medicines.join(" + ");
    const details = document.createElement("span");
    const checkedAt = new Date(record.checkedAt);
    details.textContent = `${Number.isNaN(checkedAt.getTime()) ? "Saved check" : checkedAt.toLocaleString()} · ${historySummary(record)}`;
    description.append(names, details);
    const actions = document.createElement("div");
    actions.className = "history-actions";
    const view = document.createElement("button");
    view.type = "button";
    view.className = "history-view";
    view.textContent = "View";
    view.setAttribute("aria-label", `View analysis for ${record.medicines.join(", ")}`);
    view.addEventListener("click", () => {
      medicines.splice(0, medicines.length, ...record.medicines);
      renderChips();
      renderResults(record.response);
      status.textContent = "Showing a saved analysis from this browser.";
    });
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "history-remove";
    remove.textContent = "Remove";
    remove.setAttribute("aria-label", `Remove history entry for ${record.medicines.join(", ")}`);
    remove.addEventListener("click", () => {
      analysisHistory.splice(index, 1);
      saveHistory();
      renderHistory();
    });
    actions.append(view, remove);
    item.append(description, actions);
    list.append(item);
  });
}

// Add a completed request to the top and discard only records older than the ten-item limit.
function rememberAnalysis(body) {
  if (!body?.input_resolution || !Array.isArray(body.input_resolution.original_inputs)) return;
  analysisHistory.unshift({
    id: body.request_id || `${Date.now()}-${Math.random().toString(36).slice(2)}`,
    checkedAt: body.generated_at_utc || new Date().toISOString(),
    medicines: [...body.input_resolution.original_inputs],
    response: body,
  });
  analysisHistory = analysisHistory.slice(0, HISTORY_LIMIT);
  if (!saveHistory()) status.textContent = "Analysis completed, but browser storage is unavailable; this check was not added to history.";
  renderHistory();
}

// Show exact-prefix suggestions returned from the local identity table.
function renderSuggestions(rows) {
  suggestions.replaceChildren();
  suggestionRows = rows;
  activeSuggestionIndex = -1;
  input.removeAttribute("aria-activedescendant");
  rows.forEach((row, index) => {
    const option = document.createElement("div");
    option.id = `medicine-option-${index}`;
    option.className = "suggestion";
    option.setAttribute("role", "option");
    option.setAttribute("aria-selected", "false");
    option.setAttribute("aria-posinset", String(index + 1));
    option.setAttribute("aria-setsize", String(rows.length));
    const name = document.createElement("span");
    name.textContent = row.matched_string;
    const canonical = document.createElement("small");
    canonical.textContent = row.canonical_name ? `Canonical ingredient: ${row.canonical_name}` : "Exact source name match";
    option.append(name, canonical);
    option.addEventListener("pointerdown", (event) => event.preventDefault());
    option.addEventListener("click", () => chooseSuggestion(index));
    suggestions.append(option);
  });
  suggestions.hidden = rows.length === 0;
  input.setAttribute("aria-expanded", String(rows.length > 0));
}

// Keep keyboard selection on the combobox and announce its active listbox option.
function setActiveSuggestion(index) {
  if (!suggestionRows.length) return;
  const options = [...suggestions.querySelectorAll("[role='option']")];
  activeSuggestionIndex = (index + options.length) % options.length;
  options.forEach((option, optionIndex) => option.setAttribute("aria-selected", String(optionIndex === activeSuggestionIndex)));
  input.setAttribute("aria-activedescendant", options[activeSuggestionIndex].id);
  options[activeSuggestionIndex].scrollIntoView({ block: "nearest" });
}

// Select the highlighted exact-name row and keep identity resolution explicit.
function chooseSuggestion(index) {
  const row = suggestionRows[index];
  if (!row) return;
  input.value = row.matched_string;
  renderSuggestions([]);
  addMedicine();
}

// Request suggestions only after a short prefix is typed; the API never fuzzy-matches.
input.addEventListener("input", () => {
  clearTimeout(debounceId);
  const query = input.value.trim();
  if (query.length < 2) { renderSuggestions([]); return; }
  debounceId = setTimeout(async () => {
    try {
      const response = await fetch(`/suggest?q=${encodeURIComponent(query)}`);
      const body = await response.json();
      renderSuggestions(body.results || []);
    } catch { renderSuggestions([]); }
  }, 170);
});

// Move through exact suggestions with the keyboard while preserving text entry.
input.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !suggestions.hidden) {
    event.preventDefault(); renderSuggestions([]);
  } else if (event.key === "ArrowDown" && suggestionRows.length) {
    event.preventDefault();
    setActiveSuggestion(activeSuggestionIndex < 0 ? 0 : activeSuggestionIndex + 1);
  } else if (event.key === "ArrowUp" && suggestionRows.length) {
    event.preventDefault();
    setActiveSuggestion(activeSuggestionIndex < 0 ? suggestionRows.length - 1 : activeSuggestionIndex - 1);
  } else if (event.key === "Enter" && !suggestions.hidden && activeSuggestionIndex >= 0) {
    event.preventDefault(); chooseSuggestion(activeSuggestionIndex);
  }
});

// Add the selected or typed medicine while enforcing the interface's five-item bound.
function addMedicine() {
  const value = input.value.trim();
  error.hidden = true;
  if (!value) { showInputError("Enter a medicine name."); return; }
  if (medicines.length >= 5) { showInputError("The regimen is limited to five medicines."); return; }
  if (medicines.some((item) => item.normalize("NFC").trim().toLocaleLowerCase() === value.normalize("NFC").trim().toLocaleLowerCase())) {
    showInputError("That exact medicine name is already in the regimen."); return;
  }
  medicines.push(value);
  input.value = "";
  renderSuggestions([]);
  renderChips();
  input.focus();
}

// Present a client-side validation message without exposing internals.
function showInputError(message) { error.textContent = message; error.hidden = false; }

// Submit the user regimen to the local evidence API and render the structured response.
$("#add-button").addEventListener("click", (event) => { event.preventDefault(); addMedicine(); });
form.addEventListener("submit", (event) => { event.preventDefault(); addMedicine(); });
$("#clear-button").addEventListener("click", () => { medicines.splice(0); renderChips(); input.focus(); });
$("#analyze-button").addEventListener("click", analyze);
$("#back-to-input").addEventListener("click", showLandingView);
$("#download-report").addEventListener("click", downloadReport);

// Return to the medicine-entry and history screen without discarding the current chips.
function showLandingView() {
  $("#results").hidden = true;
  $("#landing-view").hidden = false;
  window.scrollTo({ top: 0, behavior: "smooth" });
}

// Request a PDF for the same exact medicine list, then download it without naming drugs in the filename.
async function downloadReport() {
  const names = currentAnalysis?.input_resolution?.original_inputs;
  const button = $("#download-report");
  const reportStatus = $("#report-status");
  if (!Array.isArray(names) || !names.length) {
    reportStatus.textContent = "There is no completed regimen result to include in a report.";
    return;
  }
  button.disabled = true;
  reportStatus.textContent = "Preparing the report from the current local evidence tables…";
  try {
    const response = await fetch("/report.pdf", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ medicines: names }),
    });
    if (!response.ok) {
      const errorBody = await response.json().catch(() => ({}));
      throw new Error(errorBody.error?.message || "The PDF report could not be generated.");
    }
    const blob = await response.blob();
    const objectUrl = URL.createObjectURL(blob);
    const download = document.createElement("a");
    download.href = objectUrl;
    download.download = "GBDIRSS_Regimen_Evidence_Report.pdf";
    document.body.append(download);
    download.click();
    download.remove();
    setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    reportStatus.textContent = "PDF report downloaded. It includes this regimen's evidence, network, source context, and limitations.";
  } catch (error) {
    reportStatus.textContent = error instanceof Error ? error.message : "The PDF report could not be generated.";
  } finally {
    button.disabled = false;
  }
}

// Run a single analysis request and map documented validation codes to plain language.
async function analyze() {
  status.textContent = "Analyzing source records…";
  $("#analyze-button").disabled = true;
  try {
    const response = await fetch("/analyze", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ medicines }) });
    const body = await response.json();
    if (!response.ok || body.status !== "success") {
      status.textContent = errorMessage(body.error?.code, body.error?.message);
      if (body.input_resolution) { renderResults(body); rememberAnalysis(body); }
      return;
    }
    status.textContent = "Analysis complete. Review each source-backed pair below.";
    renderResults(body);
    rememberAnalysis(body);
  } catch {
    status.textContent = "The local analysis service is unavailable. Start the API and try again.";
  } finally { $("#analyze-button").disabled = medicines.length < 2 || medicines.length > 5; }
}

// Render the verdict counts, known DDInter severity, pair details, and explicit limitations.
function renderResults(body) {
  const section = $("#results");
  currentAnalysis = body;
  $("#download-report").hidden = body.status !== "success";
  $("#landing-view").hidden = true;
  section.hidden = false;
  const pairs = sortPairs(body.pairs || []);
  $("#result-count").textContent = `${pairs.length} pair${pairs.length === 1 ? "" : "s"}`;
  $("#pair-count").textContent = `${pairs.length} unordered pairs`;
  renderSummary(body.regimen?.verdict_counts || {});
  renderGauge(body.regimen?.highest_observed_severity, body.pairs || []);
  renderPairs(pairs);
  renderSourceEvidence(pairs);
  renderNetwork(pairs, body.input_resolution || {});
  const list = $("#limitations-list");
  list.replaceChildren();
  (body.limitations || []).forEach((text) => { const li = document.createElement("li"); li.textContent = text; list.append(li); });
  $("#report-status").textContent = "";
  section.scrollIntoView({ block: "start" });
}

// Show only evidence verdicts present in this regimen.
function renderSummary(counts) {
  const strip = $("#summary-strip");
  strip.replaceChildren();
  Object.entries(counts).forEach(([verdict, count]) => {
    const badge = document.createElement("span");
    badge.className = "verdict-count";
    badge.dataset.verdict = verdict;
    const label = document.createElement("span"); label.textContent = verdict.replaceAll("_", " ");
    const number = document.createElement("strong"); number.textContent = String(count);
    badge.append(label, number); strip.append(badge);
  });
}

// Place the needle only for DDInter's recorded Minor, Moderate, or Major categories.
function renderGauge(severity, pairs = []) {
  const svg = $("#severity-gauge");
  const needle = $("#gauge-needle");
  const zoneLabels = $("#gauge-label-row");
  const stateLabel = $("#gauge-state");
  const state = gaugeState(severity);
  const unknownRecorded = pairs.some((pair) => pair.severity === "Unknown" || pair.verdict === "DOCUMENTED_SEVERITY_UNKNOWN");
  svg.classList.toggle("is-neutral", state.angle === null);
  zoneLabels.classList.toggle("is-hidden", state.angle === null);
  needle.style.transform = `rotate(${state.angle ?? 0}deg)`;
  needle.classList.toggle("is-neutral", state.angle === null);
  needle.classList.toggle("is-hidden", state.angle === null);
  stateLabel.classList.toggle("is-unknown", !severity && unknownRecorded);
  stateLabel.textContent = severity ? `${severity} severity recorded` : unknownRecorded ? "Unknown severity recorded" : state.label;
  $("#gauge-desc").textContent = severity ? `${severity} severity recorded by DDInter; this is not a patient risk score.` : unknownRecorded ? "DDInter records an interaction for at least one pair, but its severity is unknown. This is not a patient risk score." : "No known DDInter severity is recorded. The centered gray pointer is a neutral display state.";
}

// Build keyboard-readable pair cards with expandable source text and mechanism chains.
function renderPairs(pairs) {
  const list = $("#pair-list");
  list.replaceChildren();
  if (!pairs.length) {
    const empty = document.createElement("p"); empty.className = "empty-pairs";
    empty.textContent = "No pairwise evidence result is available because fewer than two unique identities remain.";
    list.append(empty); return;
  }
  pairs.forEach((pair) => {
    const card = document.createElement("details"); card.className = "pair-card";
    const summary = document.createElement("summary");
    const names = document.createElement("span"); names.className = "pair-names"; names.textContent = pair.pair.join(" + ");
    const badge = document.createElement("span"); badge.className = `pair-badge ${pair.severity?.toLowerCase() || (pair.verdict === "MECHANISM_FLAGGED" ? "flagged" : "")}`;
    badge.dataset.verdict = pair.verdict;
    badge.textContent = pair.severity ? `${pair.verdict.replaceAll("_", " ")} · ${pair.severity}` : pair.verdict.replaceAll("_", " ");
    summary.append(names, badge);
    const content = document.createElement("div"); content.className = "pair-body";
    const statement = document.createElement("p"); statement.textContent = pair.summary; content.append(statement);
    if (pair.severity_conflict && pair.observed_severities?.length) {
      const conflict = document.createElement("p"); conflict.className = "severity-conflict-note";
      conflict.textContent = `DDInter source records report differing severity labels: ${pair.observed_severities.join(", ")}. Review the source evidence.`;
      content.append(conflict);
    }
    if (pair.mechanism_chain?.length) {
      const title = document.createElement("h4"); title.textContent = "Source-linked mechanism rule"; content.append(title);
      pair.mechanism_chain.forEach((rule) => {
        const line = document.createElement("p"); line.textContent = `${rule.rule_id} (${rule.rule_type || rule.rule_id}): ${rule.summary} Direction: ${rule.direction}.`; content.append(line);
        (rule.mechanism_chain || []).forEach((step) => {
          const item = document.createElement("span"); item.className = "chain-step";
          item.textContent = `${step.drug_name || step.drug_id} · ${step.role} · ${step.entity} · ${step.source_id} (${step.evidence_level})`;
          content.append(item);
        });
      });
    }
    if (pair.sources?.length) {
      const title = document.createElement("h4"); title.textContent = "Evidence sources"; content.append(title);
      pair.sources.forEach((source) => {
        const line = document.createElement("div"); line.className = "source-row";
        const parts = [source.source_id, source.source_record_ids || source.source_record_id, source.severity ? `Severity: ${source.severity}` : "", source.evidence_text || source.evidence_note || "", source.evidence_level ? `Evidence level ${source.evidence_level}` : ""].filter(Boolean);
        line.textContent = parts.join(" · "); content.append(line);
      });
    }
    card.append(summary, content); list.append(card);
  });
}

// Show source-linked mechanism context only when the current regimen has it.
function renderSourceEvidence(pairs) {
  const panel = $("#source-evidence-panel");
  const list = $("#source-evidence-list");
  list.replaceChildren();
  const explained = pairs.filter((pair) => Array.isArray(pair.mechanism_chain) && pair.mechanism_chain.length);
  panel.hidden = explained.length === 0;
  if (!explained.length) return;
  $("#source-evidence-count").textContent = `${explained.length} pair${explained.length === 1 ? "" : "s"} with matched source context`;
  explained.forEach((pair) => {
    const card = document.createElement("article");
    card.className = "source-evidence-card";
    const heading = document.createElement("h4");
    heading.textContent = pair.pair.join(" + ");
    card.append(heading);
    pair.mechanism_chain.forEach((rule) => {
      const ruleCard = document.createElement("div");
      ruleCard.className = "source-evidence-rule";
      const label = document.createElement("p");
      label.className = "source-evidence-rule-label";
      const ruleType = rule.rule_type?.replaceAll("_", " ") || rule.rule_id.replaceAll("_", " ");
      label.textContent = `${rule.rule_id.replaceAll("_", " ")} · ${ruleType} · ${rule.direction}`;
      const summary = document.createElement("p");
      summary.textContent = rule.summary;
      ruleCard.append(label, summary);
      (rule.mechanism_chain || []).forEach((step) => {
        const evidence = document.createElement("div");
        evidence.className = "source-evidence-item";
        const drug = document.createElement("strong");
        drug.textContent = step.drug_name || step.drug_id || "Medicine";
        const detail = document.createElement("span");
        const parts = [step.role, step.entity, step.strength ? `strength: ${step.strength}` : "", step.evidence_level ? `evidence level ${step.evidence_level}` : "", step.source_id, step.source_record_id ? `record ${step.source_record_id}` : "", step.source_text].filter(Boolean);
        detail.textContent = parts.join(" · ");
        evidence.append(drug, detail);
        if (step.provenance) {
          const provenance = document.createElement("small");
          provenance.textContent = `Local provenance: ${step.provenance}`;
          evidence.append(provenance);
        }
        if (typeof step.source_url === "string" && step.source_url.startsWith("https://")) {
          const source = document.createElement("a");
          source.href = step.source_url;
          source.target = "_blank";
          source.rel = "noopener noreferrer";
          source.textContent = "Open source";
          evidence.append(source);
        }
        ruleCard.append(evidence);
      });
      card.append(ruleCard);
    });
    list.append(card);
  });
}

// Render unique resolved and unresolved inputs separately from the pairs with evidence links.
function renderNetwork(pairs, resolution = {}) {
  const root = $("#network");
  root.replaceChildren();
  if (cy) { cy.destroy(); cy = null; }
  const resolved = resolution.resolved_medicines || [];
  const unresolved = resolution.unresolved_medicines || [];
  const medicinesByInput = new Map();
  resolved.forEach((item) => medicinesByInput.set(item.input, { ...item, identity_status: "RESOLVED" }));
  unresolved.forEach((item) => medicinesByInput.set(item.input, { ...item, identity_status: "UNRESOLVED" }));
  if (!medicinesByInput.size) pairs.flatMap((pair) => pair.pair || []).forEach((name) => medicinesByInput.set(name, { input: name, identity_status: "UNKNOWN" }));
  const names = [...medicinesByInput.keys()].sort((a, b) => a.localeCompare(b, "en"));
  const evidenceDegree = new Map(names.map((name) => [name, 0]));
  pairs.forEach((pair) => {
    if (["DOCUMENTED", "DOCUMENTED_SEVERITY_UNKNOWN", "SOURCE_REPORTED_ONLY", "MECHANISM_FLAGGED"].includes(pair.verdict)) {
      pair.pair?.forEach((name) => evidenceDegree.set(name, (evidenceDegree.get(name) || 0) + 1));
    }
  });
  const nodes = names.map((name) => ({ data: {
    id: name, label: name, degree: evidenceDegree.get(name) || 0,
    identityStatus: medicinesByInput.get(name)?.identity_status || "UNKNOWN",
  } }));
  const edges = pairs.map(graphEdge).filter(Boolean);
  const evidencePairs = edges.length;
  const reviewedPairs = pairs.length;
  $("#network-summary").textContent = `${nodes.length} medicine node${nodes.length === 1 ? "" : "s"} · ${reviewedPairs} pair${reviewedPairs === 1 ? "" : "s"} reviewed · ${evidencePairs} evidence link${evidencePairs === 1 ? "" : "s"}`;
  $("#network-alt").textContent = `The network shows ${nodes.length} distinct input identities and ${evidencePairs} undirected evidence ${evidencePairs === 1 ? "link" : "links"} from ${reviewedPairs} reviewed ${reviewedPairs === 1 ? "pair" : "pairs"}. This is a regimen evidence view, separate from the historical Phase 6 predictive graph. Pairs with no recorded evidence or unresolved identities remain in the pair list and are not drawn as interaction links.`;
  if (!window.cytoscape) { root.textContent = "Graph rendering is unavailable. Pair details remain available below."; return; }
  if (!nodes.length) { root.textContent = "No medicine nodes are available for this result."; return; }
  cy = window.cytoscape({ container: root, elements: { nodes, edges }, layout: { name: "circle", padding: 20, avoidOverlap: true },
    style: [
      { selector: "node", style: { shape: "round-rectangle", "background-color": "#c8e8d6", "border-width": 3, "border-color": "#477f62", label: "data(label)", color: "#173b2e", "font-size": 24, "font-weight": 700, "text-wrap": "wrap", "text-max-width": 250, "text-valign": "center", "text-halign": "center", width: "mapData(degree, 0, 4, 235, 280)", height: 90, padding: "11px" } },
      { selector: "node[identityStatus = 'UNRESOLVED']", style: { "background-color": "#f1f4f2", color: "#34423b", "border-color": "#59645f", "border-style": "dashed", "text-outline-width": 0 } },
      { selector: "edge", style: { width: 3, "line-color": "#59645f", opacity: 0.96, "curve-style": "bezier", "line-cap": "round" } },
      { selector: "edge[severity = 'Major']", style: { width: 8, "line-color": "#8e2727" } },
      { selector: "edge[severity = 'Moderate']", style: { width: 7, "line-color": "#a9430d" } },
      { selector: "edge[severity = 'Minor']", style: { width: 5, "line-color": "#9a5b00" } },
      { selector: "edge[verdict = 'DOCUMENTED_SEVERITY_UNKNOWN']", style: { width: 5, "line-color": "#475569", "line-style": "dotted" } },
      { selector: "edge[verdict = 'SOURCE_REPORTED_ONLY']", style: { width: 5, "line-color": "#615184" } },
      { selector: "edge[verdict = 'MECHANISM_FLAGGED']", style: { width: 5, "line-color": "#9a5b00", "line-style": "dashed" } },
    ] });
  cy.on("tap", "edge", (event) => {
    const index = Number(event.target.data("pairIndex"));
    const cards = $("#pair-list").querySelectorAll(".pair-card");
    cards[index]?.setAttribute("open", "open");
    cards[index]?.scrollIntoView({ block: "nearest" });
  });
}

// Initialize the accessible empty-state count and action controls.
renderChips();
renderHistory();
