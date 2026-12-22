"""Tests for isolated Phase 7 benchmark output configuration."""
from __future__ import annotations

import importlib.util
import os
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "datasets/modeling/phase7_benchmark.py"


class Phase7ReproductionTests(unittest.TestCase):
    def test_benchmark_honors_isolated_output_directory(self):
        requested_output = ROOT / "_phase7_output_path_test"
        with patch.dict(os.environ, {"GBDIRSS_PHASE7_OUTPUT_DIR": str(requested_output)}):
            spec = importlib.util.spec_from_file_location("phase7_benchmark_isolated_test", SCRIPT)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        self.assertEqual(module.OUT, requested_output.resolve())


if __name__ == "__main__":
    unittest.main()
