"""Cascade hook for a second recogniser (e.g. a vision LLM). Disabled by default.

Policy (enforced here, not left to the recogniser):
* only invoked for UNCERTAIN results of CRITICAL fields, and only when config enables it;
* the second opinion is recorded as separate evidence;
* it never changes the read value, the state, or the confidence (and so can never set it to 1).
"""

from __future__ import annotations

from typing import Protocol

import numpy as np

from .base import ReadResult


class SecondRecognizer(Protocol):
    name: str

    def read(self, field: str, crop: np.ndarray) -> str | None: ...


class NoOpRecognizer:
    name = "noop"

    def read(self, field: str, crop: np.ndarray) -> str | None:  # noqa: ARG002
        return None


def _norm(v: object) -> str:
    return " ".join(str(v).upper().split()) if v is not None else ""


def maybe_cascade(result: ReadResult, crop: np.ndarray | None, cfg: dict,
                  recognizer: SecondRecognizer | None = None) -> ReadResult:
    fb = cfg.get("fallback", {})
    if not fb.get("enabled", False):
        return result
    if result.field not in fb.get("critical_fields", []) or result.state != "uncertain" or crop is None:
        return result
    rec = recognizer or NoOpRecognizer()
    text = rec.read(result.field, crop)
    if text is None:
        result.evidence.append({"type": "second_opinion", "outcome": "not_checked", "recognizer": rec.name,
                                "reason": "second recogniser returned nothing"})
        return result
    agrees = _norm(text) in {_norm(result.raw_text), _norm(result.value_normalised)}
    result.evidence.append({"type": "second_opinion", "outcome": "agrees" if agrees else "disagrees",
                            "recognizer": rec.name, "text": text,
                            "note": "evidence only; value/state/confidence unchanged"})
    return result
