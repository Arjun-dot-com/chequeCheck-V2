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


def merge_alternatives(result: ReadResult, alternatives: list, parse, path_order: list[str],  # noqa: ANN001
                       supply_value: bool = True) -> ReadResult:
    """Add candidates from secondary reading paths (constrained decoding, segmentation, pen-only crops).

    * a CONFIDENT primary reading (calibrated threshold met) is never changed here;
    * otherwise (primary uncertain or unparsed) the first path in ``path_order`` that parses supplies the value,
      always ``uncertain`` (thresholds were calibrated on the primary path only). The path order was chosen on
      the dev writer of the printout set (eval/ocr_fields.py) and is recorded with the result.
    ``alternatives``: Candidates whose ``meta['source']`` names the path; ``parse(text) -> value | None``.
    """
    for c in alternatives:
        if c.parsed is None:
            v = parse(c.text)
            c.parsed = v
            c.parse_error = None if v is not None else (c.parse_error or "does not parse")
    seen = {(c.text, c.meta.get("source")) for c in result.candidates}
    result.candidates.extend(c for c in alternatives if (c.text, c.meta.get("source")) not in seen)
    result.provenance.append({"step": f"{result.field}.secondary_paths", "paths": path_order,
                              "n_candidates": len(alternatives), "note": "secondary candidates never change a primary value"})
    if supply_value and result.state != "confident":
        for path in path_order:
            pool = [c for c in alternatives if c.meta.get("source") == path and c.parsed is not None]
            if pool:
                best = max(pool, key=lambda c: c.score or 0.0)
                if best.parsed != result.value_normalised:
                    result.provenance.append({"step": f"{result.field}.value_from_secondary", "path": path,
                                              "primary_value": result.value_normalised, "primary_text": result.raw_text})
                    result.reasons.append(f"value from secondary path {path!r}; primary reading was "
                                          f"{result.raw_text!r} -> {result.value_normalised!r} (uncalibrated: kept uncertain)")
                result.value_normalised, result.raw_text, result.confidence = best.parsed, best.text, best.score
                if result.state == "not_detected":
                    result.state = "uncertain"
                result.calibration = "none"
                break
    return result


def agree_words_figures(words: ReadResult, figures: ReadResult) -> tuple[ReadResult, ReadResult]:
    """Cross-field agreement as a SELECTION rule.

    Amount in words and in figures are written independently. If exactly ONE paise value appears among the
    parsed candidates of both fields (any reading path), that value is selected for every field that is not
    already confident. States and confidences are NOT raised here (the existing calibrated rule in
    ``corroborate_amount_figures`` is the only promotion); the agreement is recorded as evidence for the
    reviewer and for the validation engine.
    """
    wv = {c.parsed for c in words.candidates if isinstance(c.parsed, int)}
    fv = {c.parsed for c in figures.candidates if isinstance(c.parsed, int)}
    both = wv & fv
    ev = {"type": "words_figures_agreement", "words_values": len(wv), "figures_values": len(fv)}
    if len(both) != 1:
        ev.update(outcome="none" if not both else "ambiguous", common_values=sorted(both)[:4])
        words.evidence.append(ev)
        figures.evidence.append(dict(ev))
        return words, figures
    v = next(iter(both))
    ev.update(outcome="agree", value_paise=v)
    for r in (words, figures):
        if r.state != "confident" and r.value_normalised != v:
            cand = max((c for c in r.candidates if c.parsed == v), key=lambda c: c.score or 0.0)
            r.reasons.append(f"value selected by agreement with the other amount field ({v} paise); "
                             f"previous reading {r.value_normalised!r}; still uncertain")
            r.provenance.append({"step": "words_figures_agreement", "selected": v, "previous": r.value_normalised,
                                 "candidate_text": cand.text, "candidate_source": cand.meta.get("source")})
            r.value_normalised, r.raw_text, r.confidence = v, cand.text, cand.score
            r.calibration = "none"
        r.evidence.append(dict(ev))
    return words, figures


def corroborate_amount_figures(words: ReadResult, figures: ReadResult, figures_from_template: bool = False) -> ReadResult:
    if figures.state == "confident" or words.state != "confident" or not isinstance(words.value_normalised, int):
        return figures
    if figures_from_template:  # no detector evidence for the figures region: never promoted
        figures.evidence.append({"type": "cross_field_corroboration", "outcome": "not_checked",
                                 "reason": "figures crop came from template fallback"})
        return figures
    target = words.value_normalised
    # top-K candidates of EACH reading path of the figures field (primary first)
    per_path: dict[object, int] = {}
    pool = []
    for cand in figures.candidates:
        src = cand.meta.get("source", "primary")
        if per_path.get(src, 0) < TOP_K:
            per_path[src] = per_path.get(src, 0) + 1
            pool.append(cand)
    for rank, cand in enumerate(pool, start=1):
        parsed = cand.parsed if isinstance(cand.parsed, int) else parse_amount_figures(cand.text).amount_paise
        if parsed == target:
            before = {"state": figures.state, "value": figures.value_normalised, "confidence": figures.confidence,
                      "calibration": figures.calibration, "raw_text": figures.raw_text}
            figures.evidence.append({"type": "cross_field_corroboration", "outcome": "match", "with_field": "amount_words",
                                     "candidate_source": cand.meta.get("source"),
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
                             "words_paise": target, "candidates_checked": len(pool)})
    return figures
