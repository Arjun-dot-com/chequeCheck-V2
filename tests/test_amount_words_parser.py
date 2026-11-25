"""Amount-in-words parser table (Phase 3 key component) + candidate re-ranking."""

from __future__ import annotations

import numpy as np
import pytest

from cv_core.readers.amount_words import parse_amount_words, read_amount_words
from cv_core.readers.base import Candidate, Thresholds

OK_CASES: list[tuple[str, int]] = [
    # --- the spec example and close variants
    ("Six Thousand Four hundred & Ninety Three only", 649300),
    ("Rupees Six Thousand Four Hundred and Ninety Three Only", 649300),
    ("six thousand four hundred ninety-three", 649300),
    ("SIX THOUSAND FOUR HUNDRED AND NINETY THREE ONLY", 649300),
    # --- units, teens, tens
    ("One", 100), ("Rupees Nine Only", 900), ("Eleven only", 1100), ("Nineteen", 1900),
    ("Twenty", 2000), ("Twenty One", 2100), ("twenty-one", 2100), ("Ninety Nine", 9900),
    # --- hundreds
    ("One Hundred", 10000), ("Hundred Rupees Only", 10000), ("One Hundred and Five", 10500),
    ("One Hundred Five", 10500), ("Nine Hundred Ninety Nine", 99900), ("Two Hundred and Ten Only", 21000),
    # --- thousands
    ("One Thousand", 100000), ("Ten Thousand Only", 1000000), ("Ninety Nine Thousand Nine Hundred Ninety Nine", 9999900),
    ("Two Thousand and Twenty Five", 202500), ("Five Thousand and One", 500100), ("Thousand Rupees", 100000),
    # --- lakh forms
    ("One Lakh", 10000000), ("One Lac Only", 10000000), ("Two Lakhs", 20000000), ("Two Lacs", 20000000),
    ("Rupees One Lakh Twenty Five Thousand Only", 12500000), ("One Lakh Twenty-Five Thousand", 12500000),
    ("Ninety Nine Lakh Ninety Nine Thousand Nine Hundred Ninety Nine Only", 999999900),
    ("Fourteen Lakhs Forty Four Thousand Five Hundred Forty Eight only", 144454800),
    ("One Lakh and Five Thousand", 10500000), ("Three Lakh Five", 30000500), ("Lakh Rupees Only", 10000000),
    # --- crore forms
    ("One Crore", 1000000000), ("Two Crores", 2000000000), ("One Crore Twenty Lakh", 1200000000),
    ("Five Crore Fifty Lakh Fifty Thousand Fifty", 5_50_50_050 * 100),
    ("One Hundred Crore", 100000000000), ("Twelve Crore Thirty Four Lakh Fifty Six Thousand Seven Hundred Eighty Nine", 12345678900),
    # --- paise
    ("Rupees Ten and Fifty Paise Only", 1050), ("Ten Rupees Fifty Paise", 1050), ("Ten & Paise Fifty", 1050),
    ("One Hundred and Twenty Five and Seventy Five Paise", 12575), ("One Hundred and Fifty Paise Only", 10050),
    ("Rupees Two Lakh Twenty Five Thousand Twenty Five and Fifty Paise Only", 22502550),
    ("Twenty Five Paise", 25), ("Rs. Five & Paise Five Only", 505), ("One Thousand and Paise Ninety Nine", 100099),
    # --- misspellings (bounded fuzzy correction)
    ("Six Thousnd Four Hundred", 640000), ("Fourty Two", 4200), ("Ninty Nine", 9900), ("Twelv Hundred", None),
    ("Thre Hundred", 30000), ("Eigth Thousand", 800000), ("One Lakhs Fivty Thousand", 15000000),
    ("Rupess Seven Only", 700), ("Sevnty Seven", 7700), ("One Hunderd", 10000), ("Twentyfive", 2500),
    ("Ruppees One Thousand Onli", 100000), ("Forty-Five Thousand", 4500000),
    # --- noise characters / punctuation
    ("Rupees: One Thousand, Two Hundred.", 120000), ("Rs.Five Hundred/-only", 50000), ("one   hundred   one", 10100),
    # --- recogniser junk outside the anchors
    ("Print export rupees six thousand six hundred twenty two", 662200),
    ("Rupees Two Lakhs Thirty-Four Thousand Three Hundred Sixteen only 1 000 000 19th century", 23431600),
    ("Five Rupees Fifty Paise", 550),  # number before 'rupees' is NOT dropped
]
OK_CASES = [(t, v) for t, v in OK_CASES if v is not None]

FAIL_CASES: list[tuple[str, str]] = [
    ("", "empty"),
    ("Rupees Only", "no number words"),
    ("Five Lakh Two Crore", "below 100"),  # scales out of order
    ("One Hundred Thousand", "below 100"),  # western grouping, not Indian
    ("Two Thousand Three Thousand", "repeated"),
    ("Eleven Hundred", "out of range"),
    ("And Five", "and"),
    ("Five And", "and"),
    ("Zero Rupees", "zero amount"),
    ("Twenty Twenty", "below 100"),
    ("Rupees 500 Only", "non-word"),
    ("Sixt Thousand", "ambiguous"),  # six / sixty
    ("Fiv Hundred Banana", "unknown token"),
    ("Ten and Hundred Paise", None),  # paise 'hundred' invalid
    ("One Lakh Lakh", "repeated"),
    ("Ten Paise Paise", "repeated 'paise'"),
    ("Banana Five Rupees", "unknown token"),  # junk before a number word is not trimmed
    ("Rupees Ten Only Five", "below 100"),  # number word after 'only' is not trimmed
]


@pytest.mark.parametrize("text,expected", OK_CASES)
def test_parse_ok(text: str, expected: int) -> None:
    r = parse_amount_words(text)
    assert r.ok, f"{text!r} failed: {r.reason}"
    assert r.amount_paise == expected
    assert isinstance(r.amount_paise, int)


@pytest.mark.parametrize("text,reason_part", FAIL_CASES)
def test_parse_fail_with_reason(text: str, reason_part: str | None) -> None:
    r = parse_amount_words(text)
    assert not r.ok and r.amount_paise is None and r.reason
    if reason_part:
        assert reason_part in r.reason, r.reason


def test_table_size() -> None:
    assert len(OK_CASES) + len(FAIL_CASES) >= 60


def test_corrections_recorded() -> None:
    r = parse_amount_words("Six Thousnd Fourty")
    assert r.amount_paise == 604000
    assert {c["from"] for c in r.corrections} == {"thousnd", "fourty"}
    assert all(c["edit_distance"] <= c["max_allowed"] for c in r.corrections)
    assert parse_amount_words("Twentyfive").corrections[0]["split"] is True


def test_short_tokens_never_fuzzy_corrected() -> None:
    assert not parse_amount_words("for hundred").ok  # 'for' (len 3) is not silently turned into 'four'
    assert not parse_amount_words("qwerty").ok  # 6 letters: only 1 edit allowed, 'twenty' needs 2


def test_round_trip_against_generator_styles() -> None:
    """Every style the synthetic generator can write must parse back to the same paise."""
    from synth.numwords import amount_to_words, sample_amount_paise, sample_word_style

    rng = np.random.default_rng(11)
    for _ in range(2000):
        paise = sample_amount_paise(rng, 1, 9_999_999, p_paise=0.2)
        words = amount_to_words(paise, sample_word_style(rng))
        r = parse_amount_words(words)
        assert r.ok and r.amount_paise == paise, (words, r.reason)


TH = Thresholds(version="t", calibration="synthetic_only", thresholds={"amount_words": 0.8})


def test_rerank_prefers_parsable_candidates_without_magic_weights() -> None:
    cands = [Candidate(text="Six Thousand Banana", score=0.9), Candidate(text="Six Thousand Five", score=0.7),
             Candidate(text="Sixty Thousand Five", score=0.6)]
    res = read_amount_words(cands, TH, ["m"])
    assert res.value_normalised == 600500
    assert res.confidence == pytest.approx(0.7)  # the chosen candidate's own model score, not boosted
    assert res.state == "uncertain"  # 0.7 < 0.8 threshold
    assert cands[0].parse_error and cands[0].parsed is None
    assert any("rank 1" in r for r in res.reasons)
    assert any("6000500" in r for r in res.reasons)  # the disagreeing parse is reported


def test_rerank_confident_and_nothing_parses() -> None:
    res = read_amount_words([Candidate(text="One Lakh Only", score=0.95)], TH, ["m"])
    assert res.state == "confident" and res.value_normalised == 10000000 and res.calibration == "synthetic_only"
    bad = read_amount_words([Candidate(text="qwerty", score=0.99)], TH, ["m"])
    assert bad.value_normalised is None and bad.state == "uncertain" and bad.confidence is None
    assert read_amount_words([], TH).state == "not_detected"


def test_uncalibrated_threshold_never_confident() -> None:
    th = Thresholds(version="t", thresholds={"amount_words": None})
    res = read_amount_words([Candidate(text="One Lakh Only", score=0.999)], th)
    assert res.state == "uncertain" and res.calibration == "none"
