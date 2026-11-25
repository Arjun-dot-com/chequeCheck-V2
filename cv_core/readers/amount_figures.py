"""Amount in figures: normalise recogniser candidates, validate grouping, -> integer paise."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from .base import Candidate, ReadResult, Thresholds, finalize

# Indian grouping (1,25,000), international grouping (125,000), or plain digits; optional .d / .dd paise
_INDIAN = r"\d{1,2}(?:,\d{2})*,\d{3}"
_INTL = r"\d{1,3}(?:,\d{3})+"
_PLAIN = r"\d+"
FIGURES_RE = re.compile(rf"^(?P<rupees>{_INDIAN}|{_INTL}|\d{{1,3}}|{_PLAIN})(?:\.(?P<paise>\d{{1,2}}))?$")
# Digit look-alikes, applied only when the WHOLE string then validates (recorded per char).
LOOKALIKE = {"O": "0", "o": "0", "D": "0", "Q": "0", "l": "1", "I": "1", "|": "1", "i": "1", "S": "5", "s": "5", "B": "8", "Z": "2", "z": "2"}


class FiguresParse(BaseModel):
    ok: bool
    amount_paise: int | None = None
    reason: str | None = None
    normalised_text: str | None = None
    steps: list[str] = Field(default_factory=list)


def parse_amount_figures(text: str) -> FiguresParse:
    steps: list[str] = []
    t = (text or "").strip()
    if not t:
        return FiguresParse(ok=False, reason="empty text")
    orig = t
    t = re.sub(r"^(₹|rs\.?|inr|r\$)\s*", "", t, flags=re.IGNORECASE)
    t = re.sub(r"\s*(/-|/=|=/-|-/|/|=|-|\*+)\s*$", "", t)
    t = re.sub(r"\s+", "", t)
    t = t.replace("·", ".")
    if t != orig:
        steps.append(f"strip currency/terminators/spaces: {orig!r} -> {t!r}")
    if not FIGURES_RE.match(t):
        fixed = "".join(LOOKALIKE.get(ch, ch) for ch in t)
        if fixed != t and FIGURES_RE.match(fixed):
            changes = [f"{a}->{b}@{i}" for i, (a, b) in enumerate(zip(t, fixed)) if a != b]
            steps.append(f"digit look-alike correction {changes}")
            t = fixed
    if not FIGURES_RE.match(t):
        # "/-" is often recognised as "1-", "I-", "l-", "|-", "7-": strip that pair, but ONLY if the
        # plain reading is invalid and the stripped one validates STRICTLY (grouping included).
        m2 = re.match(r"^(.*\d)[1Il|7\\/][-=]$", orig.strip())
        if m2:
            alt = re.sub(r"^(₹|rs\.?|inr|r\$)\s*", "", m2.group(1), flags=re.IGNORECASE).replace(" ", "")
            if FIGURES_RE.match(alt):
                steps.append(f"slash look-alike terminator stripped: {orig!r} -> {alt!r}")
                t = alt
    m = FIGURES_RE.match(t)
    if not m:
        return FiguresParse(ok=False, reason=f"not a valid figure amount: {t!r}", normalised_text=t, steps=steps)
    rupees = int(m.group("rupees").replace(",", ""))
    p = m.group("paise")
    paise = 0 if p is None else int(p.ljust(2, "0"))
    amount = rupees * 100 + paise
    if amount <= 0:
        return FiguresParse(ok=False, reason="zero amount", normalised_text=t, steps=steps)
    if len(m.group("rupees").replace(",", "")) > 1 and m.group("rupees").startswith("0"):
        return FiguresParse(ok=False, reason="leading zero", normalised_text=t, steps=steps)
    return FiguresParse(ok=True, amount_paise=amount, normalised_text=t, steps=steps)


def read_amount_figures(candidates: list[Candidate], thresholds: Thresholds, model_ids: list[str] | None = None,
                        provenance: list[dict] | None = None) -> ReadResult:
    steps = list(provenance or [])
    parsed: list[Candidate] = []
    for rank, c in enumerate(candidates):
        p = parse_amount_figures(c.text)
        c.parsed, c.parse_error = p.amount_paise, p.reason
        c.meta.update({"rank": rank, "normalisation": p.steps})
        if p.ok:
            parsed.append(c)
    steps.append({"step": "amount_figures.parse_candidates", "n": len(candidates), "n_parsed": len(parsed)})
    result = ReadResult(field="amount_figures", state="uncertain", candidates=candidates, model_ids=model_ids or [],
                        provenance=steps)
    if not candidates:
        result.state = "not_detected"
        result.reasons.append("recogniser returned no candidates")
        return result
    if not parsed:
        result.raw_text = candidates[0].text
        result.reasons.append(f"no candidate parsed; top-1 error: {candidates[0].parse_error}")
        return finalize(result, thresholds)
    best = max(parsed, key=lambda c: c.score if c.score is not None else -1.0)
    result.raw_text, result.value_normalised, result.confidence = best.text, best.parsed, best.score
    if best.meta["rank"]:
        result.reasons.append(f"top-1 failed to parse ({candidates[0].parse_error}); chose rank {best.meta['rank']}")
    others = sorted({c.parsed for c in parsed if c.parsed != best.parsed})  # type: ignore[type-var]
    if others:
        result.reasons.append(f"other candidates parse to different amounts: {others[:4]}")
    result.provenance.append({"step": "amount_figures.select", "chosen_rank": best.meta["rank"],
                              "normalisation": best.meta.get("normalisation")})
    return finalize(result, thresholds)
