// Pure presentation helpers are separated so their ordering and labels can be checked without a browser DOM.
export const SEVERITY_ORDER = Object.freeze({ Major: 0, Moderate: 1, Minor: 2 });

// Sort displayed pair cards by recorded severity, then by stable medicine labels.
export function sortPairs(pairs = []) {
  return [...pairs].sort((a, b) => {
    const rankA = SEVERITY_ORDER[a.severity] ?? 3;
    const rankB = SEVERITY_ORDER[b.severity] ?? 3;
    return rankA - rankB || a.pair.join("\u001f").localeCompare(b.pair.join("\u001f"), "en");
  });
}

// Convert a pair verdict into a severity edge, a flagged edge, or no edge.
export function graphEdge(pair, index) {
  if (["Major", "Moderate", "Minor"].includes(pair.severity)) {
    return { data: { id: `pair-${index}`, source: pair.pair[0], target: pair.pair[1], severity: pair.severity, pairIndex: index } };
  }
  if (pair.verdict === "MECHANISM_FLAGGED") {
    return { data: { id: `pair-${index}`, source: pair.pair[0], target: pair.pair[1], verdict: pair.verdict, pairIndex: index } };
  }
  if (pair.verdict === "DOCUMENTED_SEVERITY_UNKNOWN" || pair.verdict === "SOURCE_REPORTED_ONLY") {
    return { data: { id: `pair-${index}`, source: pair.pair[0], target: pair.pair[1], verdict: pair.verdict, pairIndex: index } };
  }
  return null;
}

// Pick the gauge needle zone only when DDInter provides a known severity.
export function gaugeState(severity) {
  if (severity === "Minor") return { angle: -58, label: "Minor severity recorded" };
  if (severity === "Moderate") return { angle: 0, label: "Moderate severity recorded" };
  if (severity === "Major") return { angle: 58, label: "Major severity recorded" };
  return { angle: null, label: "No known DDInter severity recorded" };
}

// Map server validation codes to concise input guidance.
export function errorMessage(code, fallback = "The request could not be completed.") {
  const messages = {
    INPUT_COUNT_MUST_BE_2_TO_5: "Add between two and five medicines.",
    EMPTY_MEDICINE_NAME: "Medicine names cannot be empty.",
    DUPLICATE_INPUT_NAME: "Remove the repeated medicine name.",
    DUPLICATE_CANONICAL_DRUG: "Two names resolve to the same medicine. Remove the duplicate identity.",
    MALFORMED_REQUEST: "The request could not be read. Please try again.",
  };
  return messages[code] || fallback;
}
