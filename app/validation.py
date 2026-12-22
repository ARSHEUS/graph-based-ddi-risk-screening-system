"""Strict request validation; identity resolution remains Phase 8/Phase 4.1-owned."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import unicodedata


@dataclass(frozen=True)
class ValidatedRequest:
    """Hold the validated original medicine strings for downstream resolution."""
    medicines: tuple[str, ...]


class RequestValidationError(ValueError):
    """Carry a stable validation code and user-facing message to the API layer."""
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def normalize_input(value: str) -> str:
    """Normalize only Unicode/spacing/case; do not fuzzy-match identities here."""
    return " ".join(unicodedata.normalize("NFC", value).strip().casefold().split())


def validate_payload(payload: Any) -> ValidatedRequest:
    """Reject malformed requests before names reach the identity resolver."""
    # Validate the JSON shape and regimen bounds before inspecting individual strings.
    if not isinstance(payload, dict):
        raise RequestValidationError("MALFORMED_REQUEST", "Request body must be a JSON object.")
    medicines = payload.get("medicines")
    if not isinstance(medicines, list):
        raise RequestValidationError("UNSUPPORTED_INPUT_TYPE", "'medicines' must be a JSON array of strings.")
    if not 2 <= len(medicines) <= 5:
        raise RequestValidationError("INPUT_COUNT_MUST_BE_2_TO_5", "Provide between 2 and 5 medicine names.")
    if any(not isinstance(x, str) for x in medicines):
        raise RequestValidationError("UNSUPPORTED_INPUT_TYPE", "Every medicine name must be a string.")
    if any(not normalize_input(x) for x in medicines):
        raise RequestValidationError("EMPTY_MEDICINE_NAME", "Medicine names cannot be empty or whitespace only.")
    # Catch repeated literal names here; Phase 8 separately catches canonical aliases.
    normalized = [normalize_input(x) for x in medicines]
    if len(set(normalized)) != len(normalized):
        raise RequestValidationError("DUPLICATE_INPUT_NAME", "The request repeats a medicine name; remove exact duplicate strings.")
    return ValidatedRequest(tuple(medicines))
