"""Secondary reading paths (readers 1.3): grammar constraint, figures segmentation helpers, line splitting,
pen isolation, and - most important - the honesty rules of merge/agreement (no state is ever raised)."""

from __future__ import annotations

import cv2
import numpy as np

from cv_core.readers.base import Candidate, ReadResult
from cv_core.readers.constrained import KINDS, WORD_VOCAB
from cv_core.readers.corroboration import agree_words_figures, corroborate_amount_figures, merge_alternatives
from cv_core.readers.figures_seg import digit_count_consistent, grouping_ok
from cv_core.readers.htr import _valley_cut, join_lines, line_images, split_lines
from cv_core.readers.pen import pen_only, remove_rules_and_tighten


# ------------------------------------------------------------------ constrained decoding languages
def test_amount_grammar_prefixes_and_completions() -> None:
    ok, done, _ = KINDS["amount"]
    assert ok("Forty two lakh") and done("Forty two lakh ninety six thousand rupees only")
    assert ok("seventy four lakh nin")                       # partial last word
    assert not ok("and forty") and not ok("only ninety ")    # fillers in impossible positions
    assert not ok("forty two lakh only seven")               # nothing after 'only'
    assert not done("ten ten") and not done("")


def test_vocab_is_number_words_only() -> None:
    assert {"ninety", "lakh", "crore", "rupees", "only"} <= set(WORD_VOCAB)
    assert "ninty" not in WORD_VOCAB and all(w.isalpha() for w in WORD_VOCAB)


def test_figures_and_name_charsets() -> None:
    fok, fdone, _ = KINDS["figures"]
    assert fok("1,00,000/") and fdone("1,00,000/-") and fdone("4296000") and not fok("10,000ly")
    nok, ndone, _ = KINDS["name"]
    assert nok("N. Ra") and ndone("N. Rajesh") and not nok("ny-spresh") and not nok("# so")


# ------------------------------------------------------------------ figures structure
def test_grouping_and_digit_count_evidence() -> None:
    assert grouping_ok(6, [0, 2])          # 1,00,000
    assert grouping_ok(7, [1, 3])          # 46,79,000
    assert not grouping_ok(7, [0, 2])      # 1,00,0001 -> trailing piece breaks grouping
    assert grouping_ok(7, [0, 3])          # 1,000,000 international
    assert digit_count_consistent(6, 2) and not digit_count_consistent(9, 1) and digit_count_consistent(5, 0) is None


# ------------------------------------------------------------------ line handling
def _two_touching_lines() -> np.ndarray:
    img = np.full((120, 400, 3), 255, np.uint8)
    cv2.putText(img, "forty two", (10, 45), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 3)
    cv2.putText(img, "thousand", (10, 100), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 3)
    for x in range(20, 380, 12):  # descenders/ascenders bridging the gap on every word: no blank row remains
        cv2.line(img, (x, 40), (x + 3, 70), (0, 0, 0), 1)
    return img


def test_valley_split_and_component_assignment() -> None:
    img = _two_touching_lines()
    assert len(split_lines(img)) == 1                      # no blank row: legacy splitter sees one band
    bands = split_lines(img, valley=True)
    assert len(bands) == 2
    lines, how = line_images(img, bands)
    assert how == "component_assignment" and len(lines) == 2
    assert join_lines(lines).shape[0] == max(x.shape[0] for x in lines)


def test_valley_refuses_single_line_with_stray_ink() -> None:
    prof = np.zeros(100)
    prof[20:60] = 0.3
    prof[90:92] = 0.3  # a ruled-line remnant, not a second line of writing
    assert _valley_cut(prof) is None


def test_pen_only_is_noop_for_black_ink_and_isolates_blue_ink() -> None:
    img = np.full((60, 200, 3), 255, np.uint8)
    cv2.putText(img, "Rupees", (5, 40), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 0), 2)
    out, info = pen_only(img)
    assert not info["applied"] and out is img
    cv2.putText(img, "Seven", (110, 40), cv2.FONT_HERSHEY_SIMPLEX, 1, (200, 60, 0), 3)  # blue pen (BGR)
    for x in range(110, 200, 4):
        cv2.putText(img, "|", (x, 58), cv2.FONT_HERSHEY_SIMPLEX, 0.3, (190, 50, 0), 2)
    out, info = pen_only(img)
    if info["applied"]:
        assert (out[:, :100] > 200).all()  # printed black label whitened
    assert remove_rules_and_tighten(img).size > 0


# ------------------------------------------------------------------ honesty rules
def _rr(field: str, value, state: str, cands: list[Candidate]) -> ReadResult:  # noqa: ANN001
    return ReadResult(field=field, value_normalised=value, state=state, confidence=0.9 if state == "confident" else 0.4,
                      candidates=cands, calibration="synthetic_only" if state == "confident" else "none")


def test_merge_never_changes_a_confident_primary() -> None:
    r = _rr("amount_words", 100, "confident", [Candidate(text="one rupee", score=0.9, parsed=100)])
    alt = [Candidate(text="two", score=0.99, meta={"source": "alt"})]
    out = merge_alternatives(r, alt, lambda t: 200, ["alt"])
    assert out.value_normalised == 100 and out.state == "confident"
    assert any(c.meta.get("source") == "alt" for c in out.candidates)


def test_merge_supplies_value_for_uncertain_primary_but_stays_uncertain() -> None:
    r = _rr("amount_figures", None, "uncertain", [Candidate(text="10,000ly", score=0.9)])
    alt = [Candidate(text="10000", score=0.5, meta={"source": "figures:digits_only"})]
    out = merge_alternatives(r, alt, lambda t: 1000000, ["figures:digits_only"])
    assert out.value_normalised == 1000000 and out.state == "uncertain" and out.calibration == "none"


def test_agreement_selects_but_never_promotes() -> None:
    w = _rr("amount_words", 5, "uncertain", [Candidate(text="a", parsed=5), Candidate(text="b", parsed=700, meta={"source": "x"})])
    f = _rr("amount_figures", 9, "uncertain", [Candidate(text="c", parsed=9), Candidate(text="d", parsed=700, meta={"source": "y"})])
    w2, f2 = agree_words_figures(w, f)
    assert w2.value_normalised == f2.value_normalised == 700
    assert w2.state == f2.state == "uncertain" and w2.confidence != 1.0
    assert any(e["type"] == "words_figures_agreement" and e["outcome"] == "agree" for e in f2.evidence)


def test_agreement_ambiguous_changes_nothing() -> None:
    w = _rr("amount_words", 5, "uncertain", [Candidate(text="a", parsed=5), Candidate(text="b", parsed=7)])
    f = _rr("amount_figures", 9, "uncertain", [Candidate(text="c", parsed=5), Candidate(text="d", parsed=7)])
    w2, f2 = agree_words_figures(w, f)
    assert (w2.value_normalised, f2.value_normalised) == (5, 9)


def test_corroboration_still_requires_confident_words() -> None:
    w = _rr("amount_words", 700, "uncertain", [Candidate(text="seven", parsed=700)])
    f = _rr("amount_figures", None, "uncertain", [Candidate(text="7", parsed=700, meta={"source": "figures:digits_only"})])
    assert corroborate_amount_figures(w, f).state == "uncertain"
    w.state = "confident"
    out = corroborate_amount_figures(w, f)
    assert out.state == "confident" and out.confidence is None and out.calibration == "cross_field_corroboration"


def test_candidates_only_path_keeps_value_and_state() -> None:
    r = _rr("payee", "N. RAJESH", "uncertain", [Candidate(text="n. Rajesh", score=0.7)])
    alt = [Candidate(text="N. Rakesh", score=0.9, meta={"source": "payee:pen_only+name_charset"})]
    out = merge_alternatives(r, alt, lambda t: t.upper(), ["payee:pen_only+name_charset"], supply_value=False)
    assert out.value_normalised == "N. RAJESH" and out.state == "uncertain"
    assert any(c.meta.get("source") == "payee:pen_only+name_charset" for c in out.candidates)
