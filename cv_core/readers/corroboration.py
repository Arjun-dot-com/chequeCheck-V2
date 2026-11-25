"""Cross-field corroboration: amount in figures confirmed by a confident amount in words.

If ``amount_words`` is confident and ANY of the top-5 ``amount_figures`` candidates parses to exactly
the same integer paise, the figures read becomes ``confident`` with
``calibration="cross_field_corroboration"`` and ``confidence=None`` (two independent reads agreeing is
the evidence — no invented number). The matching candidate and its rank are recorded as evidence.
No match -> the figures read is left exactly as it was (EX-01 then sends the cheque to review).
"""

from __future__ import annotations

from .amount_figures import parse_amount_figures
from .base import ReadResult

TOP_K = 5


def corroborate_amount_figures(words: ReadResult, figures: ReadResult, figures_from_template: bool = False) -> ReadResult:
    if figures.state == "confident" or words.state != "confident" or not isinstance(words.value_normalised, int):
        return figures
    if figures_from_template:  # no detector evidence for the figures region: never promoted
        figures.evidence.append({"type": "cross_field_corroboration", "outcome": "not_checked",
                                 "reason": "figures crop came from template fallback"})
        return figures
    target = words.value_normalised
    for rank, cand in enumerate(figures.candidates[:TOP_K], start=1):
        parsed = cand.parsed if isinstance(cand.parsed, int) else parse_amount_figures(cand.text).amount_paise
        if parsed == target:
            before = {"state": figures.state, "value": figures.value_normalised, "confidence": figures.confidence,
                      "calibration": figures.calibration, "raw_text": figures.raw_text}
            figures.evidence.append({"type": "cross_field_corroboration", "outcome": "match", "with_field": "amount_words",
                                     "words_paise": target, "candidate_rank": rank, "candidate_text": cand.text,
                                     "candidate_score": cand.score, "before": before})
            figures.provenance.append({"step": "cross_field_corroboration", "with_field": "amount_words",
                                       "candidate_rank": rank, "candidate_text": cand.text})
            figures.state, figures.calibration, figures.confidence = "confident", "cross_field_corroboration", None
            figures.value_normalised, figures.raw_text = target, cand.text
            figures.reasons.append(f"corroborated by confident amount in words: figures candidate rank {rank} "
                                   f"({cand.text!r}) parses to the same {target} paise")
            return figures
    figures.evidence.append({"type": "cross_field_corroboration", "outcome": "no_match", "with_field": "amount_words",
                             "words_paise": target, "candidates_checked": min(TOP_K, len(figures.candidates))})
    return figures
