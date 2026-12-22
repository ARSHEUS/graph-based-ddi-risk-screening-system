"""Central application limits, version labels, and local data-manifest access.

WHAT/WHY: Keep shared API version metadata and request limits consistent across
the evidence-first site and the earlier Phase 10 adapter.
INPUTS: Local source manifest file under datasets/external/.
OUTPUTS: Version/schema labels, size limit, and the SHA-256 of the local manifest.
DEPENDS ON: Python standard library only.
USED BY: app.api and app.api_model.
SAFETY: Hashes only the approved repository manifest; never uses request text as a path.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_VERSION = "v2"
SCHEMA_VERSION = "1"
MAX_BODY_BYTES = 16_384
DATA_MANIFEST_PATH = ROOT / "datasets" / "external" / "source_manifest.csv"


def data_manifest_sha256() -> str:
    """Return the stable digest of the checked-in source manifest or empty if absent."""
    digest = hashlib.sha256()
    try:
        with DATA_MANIFEST_PATH.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
    except OSError:
        return ""
    return digest.hexdigest()
