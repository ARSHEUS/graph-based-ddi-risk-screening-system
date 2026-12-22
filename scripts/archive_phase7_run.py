"""Create a compact, checksummed archive from an isolated Phase 7 run.

Raw prediction CSV is stored as deterministic gzip; existing artifacts are never
overwritten. The archive is intended for a supplemental project folder.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import importlib.metadata
import os
import platform
import shutil
import sys
from pathlib import Path


FILES = (
    "phase7_seed_results.csv",
    "phase7_model_results.csv",
    "phase7_ablation_results.csv",
    "phase7_calibration_results.csv",
    "phase7_feature_importance.csv",
    "phase7_runtime_results.csv",
    "phase7_experiment_manifest.csv",
    "phase7_model_leakage_audit.csv",
    "phase7_source_integrity.csv",
    "phase7_model_benchmark_report.md",
)
PREDICTIONS = "phase7_test_predictions.csv"
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def archive_run(run_dir: Path, archive_dir: Path, historical_seed_results: Path | None = None) -> Path:
    dependency_path = os.environ.get("PHASE7_DEPS")
    if dependency_path and Path(dependency_path).is_dir() and dependency_path not in sys.path:
        sys.path.insert(0, dependency_path)
    run_dir = run_dir.resolve()
    archive_dir = archive_dir.resolve()
    missing = [name for name in (*FILES, PREDICTIONS) if not (run_dir / name).is_file()]
    if missing:
        raise FileNotFoundError(f"Run directory lacks expected outputs: {', '.join(missing)}")
    if archive_dir.exists():
        raise FileExistsError(f"Refusing to overwrite an existing archive: {archive_dir}")
    archive_dir.mkdir(parents=True, exist_ok=False)
    for name in FILES:
        shutil.copyfile(run_dir / name, archive_dir / name)
    prediction_source = run_dir / PREDICTIONS
    prediction_target = archive_dir / f"{PREDICTIONS}.gz"
    with prediction_source.open("rb") as source, prediction_target.open("wb") as raw_target:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_target, mtime=0) as zipped:
            shutil.copyfileobj(source, zipped)

    from scripts.audit_saved_predictions import compare_to_saved, recompute, write_reports
    current_predictions = run_dir / PREDICTIONS
    write_reports(compare_to_saved(recompute(current_predictions), run_dir / "phase7_seed_results.csv"),
                  archive_dir / "audit_rerun")
    if historical_seed_results is not None:
        write_reports(compare_to_saved(recompute(current_predictions), historical_seed_results),
                      archive_dir / "audit_historical")

    packages = {}
    for package in ("scikit-learn", "numpy", "scipy", "joblib", "threadpoolctl"):
        try:
            packages[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            packages[package] = "not-installed-in-archiver-runtime"
    manifest = archive_dir / "archive_manifest.csv"
    fields = ["path", "bytes", "sha256"]
    with manifest.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for path in sorted(archive_dir.rglob("*")):
            if path.is_file() and path != manifest:
                writer.writerow({"path": path.relative_to(archive_dir).as_posix(), "bytes": path.stat().st_size, "sha256": file_hash(path)})

    lines = [
        "# Archived Phase 7 reproduction run", "",
        f"- Python: {sys.version.split()[0]}",
        f"- Platform: {platform.platform()}",
        "- Package versions: " + "; ".join(f"{name} {version}" for name, version in packages.items()),
        "- Predictions are gzip-compressed without changing CSV content; the audit script accepts `.csv.gz` directly.",
        "- `archive_manifest.csv` records byte size and SHA-256 for every archived result file.",
        "- Use `python -B scripts/audit_saved_predictions.py --predictions <path-to-phase7_test_predictions.csv.gz> --seed-results <path-to-phase7_seed_results.csv> --check` to recompute metrics.",
        "",
    ]
    (archive_dir / "README.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    # Refresh manifest so it also fingerprints the archive README.
    with manifest.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for path in sorted(archive_dir.rglob("*")):
            if path.is_file() and path != manifest:
                writer.writerow({"path": path.relative_to(archive_dir).as_posix(), "bytes": path.stat().st_size, "sha256": file_hash(path)})
        input_paths = {
            "INPUT::phase6_prediction_dataset.csv": ROOT / "datasets/graph/phase6_prediction_dataset.csv",
            "CODE::phase6_build.py": ROOT / "datasets/graph/phase6_build.py",
            "CODE::phase7_benchmark.py": ROOT / "datasets/modeling/phase7_benchmark.py",
            "HISTORICAL::phase7_test_predictions.csv": ROOT / "datasets/modeling/phase7_test_predictions.csv",
            "HISTORICAL::phase7_seed_results.csv": historical_seed_results,
        }
        for label, path in input_paths.items():
            writer.writerow({"path": label, "bytes": path.stat().st_size, "sha256": file_hash(path)})
    return archive_dir


def finalize_existing_archive(archive_dir: Path, historical_seed_results: Path, versions: dict[str, str]) -> Path:
    """Complete a partial archive after a run directory has been discarded."""
    archive_dir = archive_dir.resolve()
    required = [*(archive_dir / name for name in FILES), archive_dir / (PREDICTIONS + ".gz")]
    missing = [path.name for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Archive is missing expected files: {', '.join(missing)}")
    if (archive_dir / "README.md").exists() or (archive_dir / "archive_manifest.csv").exists():
        raise FileExistsError("Refusing to overwrite a completed archive README or manifest.")

    from scripts.audit_saved_predictions import compare_to_saved, recompute, write_reports
    predictions = archive_dir / (PREDICTIONS + ".gz")
    write_reports(compare_to_saved(recompute(predictions), archive_dir / "phase7_seed_results.csv"),
                  archive_dir / "audit_rerun")
    write_reports(compare_to_saved(recompute(predictions), historical_seed_results),
                  archive_dir / "audit_historical")
    lines = [
        "# Archived Phase 7 reproduction run", "",
        f"- Python: {versions.get('python', 'not recorded')}",
        f"- Platform: {versions.get('platform', 'not recorded')}",
        "- Package versions: " + "; ".join(f"{name} {version}" for name, version in versions.items() if name not in {"python", "platform"}),
        "- Predictions are gzip-compressed without changing CSV content; the audit script accepts `.csv.gz` directly.",
        "- The `audit_rerun/` directory checks archived predictions against the archived seed table; `audit_historical/` compares against the previously retained seed table.",
        "- `archive_manifest.csv` fingerprints the archived results, Phase 6 input/build code, Phase 7 benchmark code, and historical comparison files. It excludes its own hash.",
        "- Example: `python -B scripts/audit_saved_predictions.py --predictions phase7_test_predictions.csv.gz --seed-results phase7_seed_results.csv --check`.",
        "",
    ]
    (archive_dir / "README.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    manifest = archive_dir / "archive_manifest.csv"
    input_paths = {
        "INPUT::phase6_prediction_dataset.csv": ROOT / "datasets/graph/phase6_prediction_dataset.csv",
        "CODE::phase6_build.py": ROOT / "datasets/graph/phase6_build.py",
        "CODE::phase7_benchmark.py": ROOT / "datasets/modeling/phase7_benchmark.py",
        "HISTORICAL::phase7_test_predictions.csv": ROOT / "datasets/modeling/phase7_test_predictions.csv",
        "HISTORICAL::phase7_seed_results.csv": historical_seed_results,
    }
    with manifest.open("w", encoding="utf-8", newline="") as stream:
        fields = ["path", "bytes", "sha256"]
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for path in sorted(archive_dir.rglob("*")):
            if path.is_file() and path != manifest:
                writer.writerow({"path": path.relative_to(archive_dir).as_posix(), "bytes": path.stat().st_size, "sha256": file_hash(path)})
        for label, path in input_paths.items():
            writer.writerow({"path": label, "bytes": path.stat().st_size, "sha256": file_hash(path)})
    return archive_dir


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--archive-dir", type=Path, required=True)
    parser.add_argument("--historical-seed-results", type=Path)
    parser.add_argument("--finalize-existing", action="store_true",
                        help="complete an archive containing expected result tables and compressed predictions")
    parser.add_argument("--python-version", default="not-recorded")
    parser.add_argument("--platform", default="not-recorded")
    parser.add_argument("--numpy-version", default="not-recorded")
    parser.add_argument("--scipy-version", default="not-recorded")
    parser.add_argument("--scikit-learn-version", default="not-recorded")
    parser.add_argument("--joblib-version", default="not-recorded")
    parser.add_argument("--threadpoolctl-version", default="not-recorded")
    args = parser.parse_args()
    if args.finalize_existing:
        versions = {"python": args.python_version, "platform": args.platform, "numpy": args.numpy_version,
                    "scipy": args.scipy_version, "scikit-learn": args.scikit_learn_version,
                    "joblib": args.joblib_version, "threadpoolctl": args.threadpoolctl_version}
        if args.historical_seed_results is None:
            parser.error("--historical-seed-results is required with --finalize-existing")
        destination = finalize_existing_archive(args.archive_dir, args.historical_seed_results, versions)
    else:
        if args.run_dir is None:
            parser.error("--run-dir is required unless --finalize-existing is used")
        destination = archive_run(args.run_dir, args.archive_dir, args.historical_seed_results)
    print(destination)
    print(f"Archived compressed predictions: {(destination / (PREDICTIONS + '.gz')).stat().st_size:,} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
