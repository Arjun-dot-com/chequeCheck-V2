"""Payee reader + optional name matching evidence (never overwrites the read value)."""

from __future__ import annotations

import re

from rapidfuzz import fuzz

from .base import Candidate, ReadResult, Thresholds, finalize


def normalise_payee(text: str) -> str:
    t = re.sub(r"\s+", " ", text or "").strip(" .,:;-_")
    return t.upper()


def read_payee(candidates: list[Candidate], thresholds: Thresholds, model_ids: list[str] | None = None,
               provenance: list[dict] | None = None) -> ReadResult:
    steps = list(provenance or [])
    for c in candidates:
        c.parsed = normalise_payee(c.text) or None
        c.parse_error = None if c.parsed else "empty after normalisation"
    result = ReadResult(field="payee", state="uncertain", candidates=candidates, model_ids=model_ids or [], provenance=steps)
    usable = [c for c in candidates if c.parsed]
    if not candidates:
        result.state = "not_detected"
        result.reasons.append("recogniser returned no candidates")
        return result
    if not usable:
        result.raw_text = candidates[0].text
        result.reasons.append("no non-empty candidate")
        return finalize(result, thresholds)
    best = max(usable, key=lambda c: c.score or 0)
    result.raw_text, result.value_normalised, result.confidence = best.text, best.parsed, best.score
    result.provenance.append({"step": "payee.normalise", "rule": "collapse spaces, strip edge punctuation, upper-case"})
    return finalize(result, thresholds)


def match_against(result: ReadResult, names: list[str], min_similarity: float = 0.9) -> dict:
    """Evidence item comparing the read payee (and its candidates) with expected names.

    Returns a separate ``payee_match`` evidence dict. The ReadResult value is NOT modified.
    """
    if result.value_normalised is None or not names:
        return {"type": "payee_match", "outcome": "not_checked",
                "reason": "no payee value" if result.value_normalised is None else "no names to match"}
    best_name, best_sim, via = None, 0.0, None
    texts = [(str(result.value_normalised), "read_value")] + [(str(c.parsed), f"candidate:{c.text}") for c in result.candidates if c.parsed]
    for name in names:
        n = normalise_payee(name)
        for t, src in texts:
            sim = fuzz.token_sort_ratio(t, n) / 100  # rapidfuzz returns 0-100 -> 0-1
            if sim > best_sim:
                best_name, best_sim, via = name, sim, src
    return {"type": "payee_match", "outcome": "match" if best_sim >= min_similarity else "no_match",
            "best_name": best_name, "similarity": round(best_sim, 4), "matched_via": via,
            "min_similarity": min_similarity, "read_value_unchanged": result.value_normalised}
