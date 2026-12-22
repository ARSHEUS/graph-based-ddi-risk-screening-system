# GBDIRSS

**Graph-Based Drug Interaction Risk Screening System** is an academic research prototype that organizes available drug–drug interaction (DDI) evidence for small medicine regimens. It validates medicine-name input, resolves exact identities using a prepared RxNorm lookup, checks each generated pair against the included evidence tables, and presents a regimen summary with source-linked context where available.

The website is an evidence-review interface. Its output reflects records found in the prepared datasets and does not make clinical decisions. No match in the included data should be read as proof that a pair has no interaction. Mechanism context describes source-linked biological records; it is not a patient-specific outcome. Historical graph-model experiments are separate from the current website and are not used to produce website results.

This source release contains the current application code and documentation. It does not add or update dataset payloads. The repository inherits starter source files under `backend/data/` from its original history; those are not the prepared tables expected by the current web application. To return analyses, provision the required prepared files under `datasets/` under their applicable access terms. Without them, the service may report unavailable data.

## Project scope

- Accepts **2–5 medicine names** per analysis.
- Uses exact prepared identity aliases with case and whitespace normalization; no fuzzy spelling correction.
- Reports unresolved and ambiguous names instead of guessing.
- Flags distinct input names that resolve to the same canonical identity.
- Generates each unique unordered pair once. Four distinct resolved medicines produce six pairs; five produce ten.
- Displays available source evidence and severity only when the source provides it.
- Shows selected source-linked mechanism context when a prepared rule matches.
- Runs locally on CPU with Python and a browser; no GPU, database server, external API, or frontend build is required for the website.

## Quick start

Requirements: Python 3.10 or later and the separately provisioned prepared dataset files described below.

In VS Code, open the repository folder and run this in PowerShell:

```powershell
python -B run_web.py --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000/> and enter two to five medicines. Keep the terminal open while using the site. Stop the server with `Ctrl+C`.

Before launching, confirm that the required local data tables are present. This source release does not contain those tables; the service may report unavailable data if they have not been provisioned.

The application uses port 8000 by default. If it is already occupied, stop the earlier GBDIRSS server from its terminal before starting another instance.

To use the command-line interface instead:

```powershell
python -B run_terminal.py
```

## API

The local web server provides:

- `GET /health` — reports whether the service is available.
- `GET /suggest?q=war` — returns exact-prefix medicine suggestions.
- `POST /analyze` — validates and analyzes a regimen.

Example request in PowerShell:

```powershell
$body = @{ medicines = @('warfarin', 'aspirin', 'ibuprofen') } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/analyze' `
  -ContentType 'application/json' -Body $body
```

The request must contain a JSON array of two to five non-empty strings. Repeated literal names are rejected. Canonical duplicates are reported after identity resolution and do not create an artificial pair. Unknown names remain unresolved.

## Evidence sources used by a prepared deployment

| Source | Role in this project |
|---|---|
| RxNorm (NLM) | Prepared medicine-name and identity lookup. |
| DDInter 2.0 | Recorded pair evidence and source-reported severity where available. |
| DrugBank-derived tables | Source-reported interaction and target context where available in the prepared files. |
| FDA CYP examples | Selected enzyme and transporter role context for supported mechanism rules. |

Coverage differs by pair. The source tables can be incomplete, and the project does not treat missing records as negative evidence. Source inclusion does not imply endorsement or validation of this prototype. This repository does not download source data automatically. Obtain and prepare datasets only under their applicable access and redistribution terms.

## Architecture and repository map

```text
Browser interface (frontend/)
        |
Local Python web service (run_web.py, app/)
        |
Validation -> exact identity lookup -> pair generation
        |
Prepared evidence and mechanism tables (datasets/)
        |
Pair results and regimen summary
```

| Path | Purpose |
|---|---|
| `app/` | Input validation, identity resolution, data loading, analysis service, API, and report formatting. |
| `pipeline/regimen/` | Pair generation and regimen evidence aggregation. |
| `pipeline/mechanism/` | Source-linked mechanism rules. |
| `frontend/` | Browser interface and network visualization assets. |
| `backend/data/` | Starter source files inherited from the initial repository; not read by the current web service. |
| `datasets/identity/` | Expected location for the prepared identity lookup and identity summaries; provision separately. |
| `datasets/integrated/`, `datasets/ddinter2.0/`, `datasets/drugbank/`, `datasets/mechanism/` | Expected locations for prepared source evidence and derived tables; provision separately. |
| `datasets/graph/`, `datasets/modeling/` | Locations for separate research graph and model-evaluation artifacts; not loaded by the current website. |
| `tests/` | Automated regression tests. |
| `scripts/` | Explicit audit, build, and measurement utilities. |

The network on the result page describes evidence for the submitted regimen. It is not the graph representation used in the historical model experiments. Pair cards are the full list reviewed; the drawing may omit pairs with no drawable evidence link.

## Model evaluation context

The repository retains a separate graph-feature model study. Its task compares DDInter-recorded positive pairs with sampled pairs absent from the included interaction tables. These sampled controls are not confirmed non-interactions. Pair-holdout and drug-disjoint evaluation answer different questions; high performance on held-out pairs does not establish performance for medicines absent from training. Under the saved drug-disjoint evaluation, the selected topology features were unavailable for held-out medicines and ranking was near the prevalence baseline.

These experiments do not generate live website results. Their scores describe the defined research dataset and split only; they are not patient-level estimates. Consult the experiment files and manifests before quoting metrics or reproducing results.

## Development checks

Run the existing unit and regression suite with:

```powershell
python -B -m unittest discover -s tests -v
```

Measure the application using the repository script:

```powershell
python -B scripts/measure_web_performance.py
```

Performance measurements depend on the runtime and host. Do not describe in-process timings as end-to-end browser request latency unless that path was measured directly.

## Data, licensing, and reproducibility

This branch does not add or update raw or prepared dataset payloads. The inherited starter files under `backend/data/` may have terms that differ from the prepared files expected under `datasets/`. Availability in a repository does not establish permission to redistribute. Check applicable source terms before copying or publishing data. Record the source release, retrieval date, file hashes, transformations, and access conditions for any reproducibility release. Do not add restricted source files, credentials, or personal information to Git.

For repeatable experiments, preserve the exact code revision, Python and dependency versions, split definitions, random seeds, input hashes, and output hashes. Dataset changes should be reviewed separately from application code because they can alter evidence coverage and model results.

## Privacy and intended use

The prototype accepts medicine names and does not require patient identifiers. Avoid entering personal or patient information. Results are for academic research and demonstration; users should not use this interface to make treatment or medication decisions.

## Contribution workflow

1. Create a focused branch for a change.
2. Keep source-code, dataset, and generated-document changes separate when possible.
3. Update or add regression coverage for behavior changes.
4. Run relevant checks and record the command and result.
5. Review the diff for accidental dataset, report, cache, credential, or temporary-file changes before committing.

## License

No repository-wide software or data license is declared here. Obtain project-owner and source-provider approval before redistribution, and add a license file only after the applicable permissions are confirmed.
