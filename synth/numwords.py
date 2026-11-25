"""Indian-system amount rendering: words (with realistic writer variations) and figures.

All amounts are integer paise. Nothing in this module uses floats for money
(the log-uniform *sampler* uses a float exponent only to choose an integer).
"""

from __future__ import annotations

import math
import re
from typing import Literal

import numpy as np
from pydantic import BaseModel

ONES = (
    "", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
    "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
    "Seventeen", "Eighteen", "Nineteen",
)
TENS = ("", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety")


class WordStyle(BaseModel):
    """How a particular writer spells out an amount."""

    prefix: Literal["Rupees ", "Rs. ", ""] = "Rupees "
    suffix: Literal[" Only", " only", ""] = " Only"
    use_and: bool = False  # "One Hundred and Five"
    hyphenate: bool = False  # "Twenty-Five" vs "Twenty Five"
    lakh: Literal["Lakh", "Lac", "Lakhs", "Lacs"] = "Lakh"  # plural forms used only when count > 1
    crore: Literal["Crore", "Crores"] = "Crore"
    case: Literal["title", "lower", "upper", "sentence"] = "title"
    paise_style: Literal["and_paise", "amp_paise"] = "and_paise"
    include_paise: bool = True


def _two_digits(n: int, hyphenate: bool) -> str:
    if n < 20:
        return ONES[n]
    tens, ones = divmod(n, 10)
    if ones == 0:
        return TENS[tens]
    return f"{TENS[tens]}{'-' if hyphenate else ' '}{ONES[ones]}"


def _three_digits(n: int, style: WordStyle, allow_and: bool) -> list[str]:
    hundreds, rest = divmod(n, 100)
    parts: list[str] = []
    if hundreds:
        parts.append(f"{ONES[hundreds]} Hundred")
    if rest:
        if parts and style.use_and:
            parts.append("and")
        elif not parts and allow_and and style.use_and:
            parts.append("and")
        parts.append(_two_digits(rest, style.hyphenate))
    return parts


def _scale_word(base: str, count: int) -> str:
    """Pluralise Lakh/Lac/Crore only when the writer's style is plural and count > 1."""
    if base in ("Lakhs", "Lacs", "Crores"):
        return base if count > 1 else base[:-1]
    return base


def rupees_to_words_core(rupees: int, style: WordStyle | None = None) -> str:
    """Words for a whole-rupee amount in the Indian system (no prefix/suffix/case)."""
    style = style or WordStyle()
    if rupees < 0:
        raise ValueError("amount must be non-negative")
    if rupees == 0:
        return "Zero"
    crore, rem = divmod(rupees, 10**7)
    lakh, rem = divmod(rem, 10**5)
    thousand, rem = divmod(rem, 1000)
    parts: list[str] = []
    if crore:
        # Amounts >= 100 crore reuse the Indian system for the crore count.
        inner = rupees_to_words_core(crore, style.model_copy(update={"use_and": False}))
        parts.append(f"{inner} {_scale_word(style.crore, crore)}")
    if lakh:
        parts.append(f"{_two_digits(lakh, style.hyphenate)} {_scale_word(style.lakh, lakh)}")
    if thousand:
        parts.append(f"{_two_digits(thousand, style.hyphenate)} Thousand")
    if rem:
        parts.extend(_three_digits(rem, style, allow_and=bool(parts)))
    return " ".join(parts)


def _apply_case(text: str, case: str) -> str:
    if case == "lower":
        return text.lower()
    if case == "upper":
        return text.upper()
    if case == "sentence":
        low = text.lower()
        return low[:1].upper() + low[1:]
    return text


def amount_to_words(amount_paise: int, style: WordStyle | None = None) -> str:
    """Full amount-in-words string as a writer would put it on a cheque."""
    if not isinstance(amount_paise, int) or isinstance(amount_paise, bool):
        raise TypeError("amount_paise must be an int (paise), never a float")
    style = style or WordStyle()
    rupees, paise = divmod(amount_paise, 100)
    text = style.prefix + rupees_to_words_core(rupees, style)
    if paise and style.include_paise:
        paise_words = _two_digits(paise, style.hyphenate)
        if style.paise_style == "amp_paise":
            text += f" & Paise {paise_words}"
        else:
            text += f" and {paise_words} Paise"
    text += style.suffix
    return _apply_case(text, style.case)


def format_indian_grouping(rupees: int) -> str:
    """1234567 -> '12,34,567'."""
    s = str(rupees)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join(groups) + "," + tail


FigureStyle = Literal["slash_dash", "dot_zero", "plain_slash"]


def amount_to_figures(amount_paise: int, style: FigureStyle = "slash_dash") -> str:
    """Figures as written in the amount box: '1,25,000/-', '1,25,000.00', '1,25,000.50'."""
    rupees, paise = divmod(amount_paise, 100)
    grouped = format_indian_grouping(rupees)
    if paise:
        return f"{grouped}.{paise:02d}"
    if style == "dot_zero":
        return f"{grouped}.00"
    if style == "plain_slash":
        return f"{grouped}/="
    return f"{grouped}/-"


_FIGURES_RE = re.compile(r"^(?:₹|RS\.?|INR)?\s*(\d{1,3}(?:,\d{2})*,\d{3}|\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?\s*(?:/-|/=|-|=|/)?$")


def parse_figures_paise(text: str | None) -> int | None:
    """Strict parse of amount-in-figures text to integer paise; None if not unambiguous.

    Accepts Indian ('1,25,000') or international ('125,000') grouping, an optional
    '.dd' paise part and trailing '/-' '/=' marks. No floats are used.
    """
    if text is None:
        return None
    t = " ".join(text.upper().split()).replace(" ", "")
    m = _FIGURES_RE.match(t)
    if not m:
        return None
    rupees = int(m.group(1).replace(",", ""))
    frac = m.group(2)
    paise = 0 if frac is None else int(frac.ljust(2, "0"))
    return rupees * 100 + paise


def sample_amount_paise(
    rng: np.random.Generator,
    min_rupees: int = 1,
    max_rupees: int = 9_999_999,
    p_paise: float = 0.08,
) -> int:
    """Log-uniform whole-rupee amount, occasionally with non-zero paise. Returns int paise."""
    lo, hi = math.log(min_rupees), math.log(max_rupees + 1)
    rupees = int(math.exp(rng.uniform(lo, hi)))
    rupees = min(max(rupees, min_rupees), max_rupees)
    paise = int(rng.integers(1, 100)) if rng.random() < p_paise else 0
    return rupees * 100 + paise


def sample_word_style(rng: np.random.Generator) -> WordStyle:
    """Random writer style. Paise are always written when present, so words == figures in GT."""
    def pick(options: list, probs: list[float]):  # noqa: ANN001 - tiny helper
        return options[int(rng.choice(len(options), p=probs))]

    return WordStyle(
        prefix=pick(["Rupees ", "Rs. ", ""], [0.7, 0.1, 0.2]),
        suffix=pick([" Only", " only", ""], [0.55, 0.3, 0.15]),
        use_and=bool(rng.random() < 0.3),
        hyphenate=bool(rng.random() < 0.35),
        lakh=pick(["Lakh", "Lac", "Lakhs", "Lacs"], [0.45, 0.2, 0.25, 0.1]),
        crore=pick(["Crore", "Crores"], [0.6, 0.4]),
        case=pick(["title", "lower", "upper", "sentence"], [0.55, 0.1, 0.2, 0.15]),
        paise_style=pick(["and_paise", "amp_paise"], [0.6, 0.4]),
        include_paise=True,
    )


def sample_figure_style(rng: np.random.Generator) -> FigureStyle:
    options: list[FigureStyle] = ["slash_dash", "dot_zero", "plain_slash"]
    return options[int(rng.choice(3, p=[0.8, 0.12, 0.08]))]
