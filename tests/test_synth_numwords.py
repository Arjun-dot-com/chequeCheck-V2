"""Tests for Indian number-to-words, figures formatting and amount sampling."""

from __future__ import annotations

import numpy as np
import pytest

from synth.numwords import (
    WordStyle,
    amount_to_figures,
    amount_to_words,
    format_indian_grouping,
    parse_figures_paise,
    rupees_to_words_core,
    sample_amount_paise,
    sample_figure_style,
    sample_word_style,
)

# --------------------------------------------------------------------------- test-only oracle
# A tiny reference words->paise parser used ONLY to verify generated text. The
# production words parser is a Phase-3 deliverable and must not depend on this.
_UNITS = {w.lower(): i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * (i + 2) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
_SCALES = {"hundred": 100, "thousand": 1000, "lakh": 10**5, "lakhs": 10**5, "lac": 10**5, "lacs": 10**5,
           "crore": 10**7, "crores": 10**7}


def _oracle_words_to_int(tokens: list[str]) -> int:
    total, current = 0, 0
    for t in tokens:
        if t in _UNITS:
            current += _UNITS[t]
        elif t in _TENS:
            current += _TENS[t]
        elif t == "hundred":
            current *= 100
        elif t in _SCALES:
            if _SCALES[t] == 10**7:
                total = (total + current) * 10**7
            else:
                total += current * _SCALES[t]
            current = 0
        elif t == "and":
            continue
        else:
            raise ValueError(t)
    return total + current


def oracle_words_to_paise(text: str) -> int:
    t = text.lower().replace("-", " ").replace("rs.", " ").replace("rupees", " ").replace("only", " ")
    tokens = t.replace("&", " and ").split()
    paise = 0
    if "paise" in tokens:
        i = tokens.index("paise")
        if i + 1 < len(tokens):  # "... and paise fifty"
            paise = _oracle_words_to_int(tokens[i + 1:])
            tokens = tokens[: i - 1]  # drop "and paise"
        else:  # "... and fifty paise": walk back to the nearest "and"
            j = len(tokens) - 2
            while tokens[j] != "and":
                j -= 1
            paise = _oracle_words_to_int(tokens[j + 1: -1])
            tokens = tokens[:j]
    return _oracle_words_to_int(tokens) * 100 + paise


# --------------------------------------------------------------------------- tests


@pytest.mark.parametrize(
    "rupees,expected",
    [
        (1, "One"),
        (15, "Fifteen"),
        (105, "One Hundred Five"),
        (1000, "One Thousand"),
        (125000, "One Lakh Twenty Five Thousand"),
        (9999999, "Ninety Nine Lakh Ninety Nine Thousand Nine Hundred Ninety Nine"),
        (10000000, "One Crore"),
        (123456789, "Twelve Crore Thirty Four Lakh Fifty Six Thousand Seven Hundred Eighty Nine"),
    ],
)
def test_core_words(rupees: int, expected: str) -> None:
    assert rupees_to_words_core(rupees) == expected


def test_style_variations() -> None:
    p = 2_25_025 * 100 + 50
    assert amount_to_words(p, WordStyle()) == "Rupees Two Lakh Twenty Five Thousand Twenty Five and Fifty Paise Only"
    s = WordStyle(prefix="", suffix=" only", hyphenate=True, lakh="Lakhs", use_and=True, case="lower",
                  paise_style="amp_paise")
    assert amount_to_words(p, s) == "two lakhs twenty-five thousand and twenty-five & paise fifty only"
    assert amount_to_words(1_00_000 * 100, WordStyle(lakh="Lakhs")) == "Rupees One Lakh Only"  # singular for 1
    assert amount_to_words(3_00_000 * 100, WordStyle(lakh="Lacs", case="upper")) == "RUPEES THREE LACS ONLY"
    assert amount_to_words(2 * 10**7 * 100, WordStyle(crore="Crores")) == "Rupees Two Crores Only"


def test_rejects_float_money() -> None:
    with pytest.raises(TypeError):
        amount_to_words(12.5)  # type: ignore[arg-type]


@pytest.mark.parametrize("rupees,expected", [(0, "0"), (999, "999"), (1000, "1,000"), (125000, "1,25,000"),
                                             (9999999, "99,99,999"), (123456789, "12,34,56,789")])
def test_indian_grouping(rupees: int, expected: str) -> None:
    assert format_indian_grouping(rupees) == expected


def test_figures_format_and_parse() -> None:
    assert amount_to_figures(125000 * 100) == "1,25,000/-"
    assert amount_to_figures(125000 * 100 + 50) == "1,25,000.50"
    assert amount_to_figures(7 * 100, "dot_zero") == "7.00"
    assert parse_figures_paise("1,25,000/-") == 12_500_000
    assert parse_figures_paise("₹ 1,25,000.5") == 12_500_050
    assert parse_figures_paise("Rs. 125,000/=") == 12_500_000
    assert parse_figures_paise("12O0/-") is None  # letter O -> ambiguous, refuse
    assert parse_figures_paise("") is None
    assert parse_figures_paise(None) is None


def test_words_and_figures_round_trip_random() -> None:
    """Generated words and figures both encode the sampled integer paise, over many styles."""
    rng = np.random.default_rng(7)
    for _ in range(3000):
        paise = sample_amount_paise(rng, 1, 9_999_999, p_paise=0.2)
        assert isinstance(paise, int) and 100 <= paise <= 9_999_999 * 100 + 99
        words = amount_to_words(paise, sample_word_style(rng))
        assert oracle_words_to_paise(words) == paise, words
        assert parse_figures_paise(amount_to_figures(paise, sample_figure_style(rng))) == paise


def test_sampling_is_deterministic_and_log_uniform() -> None:
    a = [sample_amount_paise(np.random.default_rng(1)) for _ in range(3)]
    b = [sample_amount_paise(np.random.default_rng(1)) for _ in range(3)]
    assert a == b
    rng = np.random.default_rng(3)
    vals = np.array([sample_amount_paise(rng, p_paise=0.0) // 100 for _ in range(4000)])
    # log-uniform over [1, 1e7): roughly equal mass per decade
    decades = np.histogram(np.log10(vals), bins=7, range=(0, 7))[0] / len(vals)
    assert decades.min() > 0.09 and decades.max() < 0.20
