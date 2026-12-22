"""Measure v2 API cache startup, single- and five-medicine latency, and memory."""
from __future__ import annotations

import csv
import math
import platform
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.analysis_service import AnalysisServiceV2
from app.data_layer import DataLayerV2


RUNTIME_DATA = [
    ROOT / "datasets/identity/identity_lookup.csv",
    ROOT / "datasets/audit/final_identity_crosswalk.csv",
    ROOT / "datasets/audit/final_identity_unresolved.csv",
    ROOT / "datasets/integrated/canonical_ddi_relationships.csv",
    ROOT / "datasets/integrated/evidence_view.csv",
    ROOT / "datasets/integrated/drug_entities.csv",
    ROOT / "datasets/integrated/drugbank_interactions.csv",
    ROOT / "datasets/integrated/drug_targets.csv",
    ROOT / "datasets/integrated/drugbank_mechanisms.csv",
    ROOT / "datasets/integrated/unresolved_identity_links.csv",
    *[ROOT / "datasets/mechanism" / name for name in (
        "drug_enzyme_role.csv", "drug_transporter_role.csv", "drug_target_action.csv",
        "drug_atc.csv", "drug_category.csv", "conflicts.csv")],
]


def peak_working_set_mb():
    """Read the current process working set on Windows when the OS API is available."""
    try:
        import ctypes
        from ctypes import wintypes
        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
        counters = PMC(); counters.cb = ctypes.sizeof(PMC)
        psapi = ctypes.WinDLL("psapi", use_last_error=True); kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
        if psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            return counters.PeakWorkingSetSize / (1024 * 1024)
    except Exception:
        pass
    return ""


def main():
    """Measure startup and in-process analysis; do not impose a hardware threshold."""
    started = time.perf_counter()
    service = AnalysisServiceV2(DataLayerV2())
    startup = time.perf_counter() - started
    cases = {"two_medicines": ["Tofacitinib", "Everolimus"],
             "five_medicines": ["Abacavir", "Acamprosate", "Abaloparatide", "Abatacept", "Abciximab"]}
    rows = []
    data_bytes = sum(path.stat().st_size for path in RUNTIME_DATA if path.is_file())
    for label, medicines in cases.items():
        samples = []
        for _ in range(12):
            began = time.perf_counter()
            result = service.analyze({"medicines": medicines})
            samples.append(time.perf_counter() - began)
            if result.get("status") != "success":
                raise SystemExit(f"Performance case {label} did not analyze successfully: {result.get('status')}")
        p95 = sorted(samples)[max(0, math.ceil(0.95 * len(samples)) - 1)]
        rows.append({"measurement": label, "measurement_mode": "in_process_service_only",
                     "python_version": sys.version.split()[0], "platform": platform.platform(),
                     "runtime_data_file_count": sum(path.is_file() for path in RUNTIME_DATA),
                     "runtime_data_bytes": data_bytes, "startup_seconds": f"{startup:.6f}",
                     "analysis_median_seconds": f"{statistics.median(samples):.6f}",
                     "analysis_p95_seconds": f"{p95:.6f}", "analysis_max_seconds": f"{max(samples):.6f}",
                     "iterations": len(samples), "process_peak_working_set_mb": peak_working_set_mb(),
                     "http_latency_measured": "false", "http_measurement_note": "Loopback HTTP is measured separately; this script only times service.analyze.",
                     "phase6_table_loaded": "false", "phase7_table_loaded": "false"})
    path = ROOT / "docs/performance_measurements.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader(); writer.writerows(rows)
    print(path)
    for row in rows:
        print(row)


if __name__ == "__main__":
    main()
