"""Printed-field readers (trocr-base-printed candidates): IFSC, account number, bank block."""

from __future__ import annotations

import csv
import logging
import re
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field

from .base import Candidate, ReadResult, Thresholds, finalize

LOGGER = logging.getLogger(__name__)
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
TO_LETTER = {"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z", "6": "G"}
TO_ZERO = {"O": "0", "Q": "0", "D": "0", "U": "0"}
TO_DIGIT = {"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "|": "1", "S": "5", "B": "8", "Z": "2"}


class IfscParse(BaseModel):
    ok: bool
    ifsc: str | None = None
    reason: str | None = None
    corrections: list[str] = Field(default_factory=list)


def parse_ifsc(text: str) -> IfscParse:
    """IFSC from recogniser text. Real leaves print a LABEL before the code ("IFS CODE - UTIB0000426",
    "RTGS / NEFT IFSC Code : ICIC0006308"): the code right after the label is used; otherwise a unique valid
    11-character window. Two different valid candidates -> failure (ambiguous), never a guess."""
    t = re.sub(r"[^A-Za-z0-9|]", "", (text or "").upper())
    t0 = re.sub(r"^IFS(C|CODE|CCODE)?", "", t) if len(t) > 11 else t
    if len(t0) == 11:
        return _parse_ifsc11(t0)
    if len(t) < 11:
        return IfscParse(ok=False, reason=f"length {len(t)} != 11 after cleanup ({t!r})")
    labels = list(re.finditer(r"IFSC?CODE|IFSC|CODE", t))
    if labels:
        tail = t[labels[-1].end():]
        if len(tail) >= 11:
            p = _parse_ifsc11(tail[:11])
            if p.ok:
                p.corrections.insert(0, f"label before code ignored: {t[:labels[-1].end()]!r}")
                return p
    found = {}
    for i in range(len(t) - 10):
        p = _parse_ifsc11(t[i:i + 11])
        if p.ok:
            found.setdefault(p.ifsc, p)
    if len(found) == 1:
        p = next(iter(found.values()))
        p.corrections.insert(0, f"unique IFSC found inside {t!r}")
        return p
    if len(found) > 1:
        return IfscParse(ok=False, reason=f"ambiguous: several valid IFSC candidates in {t!r}: {sorted(found)[:3]}")
    return IfscParse(ok=False, reason=f"no valid IFSC in {t!r} (length {len(t)})")


def _parse_ifsc11(t: str) -> IfscParse:
    if len(t) != 11:
        return IfscParse(ok=False, reason=f"length {len(t)} != 11 after cleanup ({t!r})")
    chars = list(t)
    corr: list[str] = []
    for i in range(4):  # bank code: letters only
        if chars[i] in TO_LETTER:
            corr.append(f"pos{i + 1}:{chars[i]}->{TO_LETTER[chars[i]]}")
            chars[i] = TO_LETTER[chars[i]]
    if chars[4] != "0":  # 5th character is always zero
        if chars[4] in TO_ZERO:
            corr.append(f"pos5:{chars[4]}->0")
            chars[4] = "0"
        else:
            return IfscParse(ok=False, reason=f"5th character {chars[4]!r} is not 0", corrections=corr)
    branch = chars[5:]
    if sum(ch.isdigit() for ch in branch) >= 4:  # branch part is numeric -> fix look-alikes in it
        for i, ch in enumerate(branch):
            if ch in TO_DIGIT:
                corr.append(f"pos{i + 6}:{ch}->{TO_DIGIT[ch]}")
                chars[5 + i] = TO_DIGIT[ch]
    out = "".join(chars)
    if not IFSC_RE.match(out):
        return IfscParse(ok=False, reason=f"{out!r} does not match IFSC format", corrections=corr)
    return IfscParse(ok=True, ifsc=out, corrections=corr)


@lru_cache(maxsize=2)
def load_ifsc_master(path: str) -> frozenset[str] | None:
    p = Path(path)
    if not p.is_file():
        return None
    with open(p, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        col = next((c for c in (reader.fieldnames or []) if c.strip().upper() == "IFSC"), None)
        if col is None:
            LOGGER.warning("IFSC master %s has no IFSC column", p)
            return None
        return frozenset(row[col].strip().upper() for row in reader if row.get(col))


def ifsc_lookup_evidence(ifsc: str | None, master_csv: str | None) -> dict:
    if ifsc is None:
        return {"type": "ifsc_lookup", "outcome": "not_checked", "reason": "no IFSC value read"}
    master = load_ifsc_master(master_csv) if master_csv else None
    if master is None:
        return {"type": "ifsc_lookup", "outcome": "not_checked", "reason": f"IFSC master not available ({master_csv})"}
    if ifsc in master:
        return {"type": "ifsc_lookup", "outcome": "pass", "ifsc": ifsc, "master": master_csv}
    return {"type": "ifsc_lookup", "outcome": "fail_unverified", "ifsc": ifsc, "master": master_csv,
            "reason": "IFSC not in master list (could be OCR error, new branch, or invalid)"}


def _select(field: str, candidates: list[Candidate], parse, thresholds: Thresholds, model_ids, provenance) -> ReadResult:  # noqa: ANN001
    parsed = []
    for rank, c in enumerate(candidates):
        value, err, notes = parse(c.text)
        c.parsed, c.parse_error = value, err
        c.meta.update({"rank": rank, "normalisation": notes})
        if value is not None:
            parsed.append(c)
    result = ReadResult(field=field, state="uncertain", candidates=candidates, model_ids=model_ids or [],
                        provenance=list(provenance or []) + [{"step": f"{field}.parse_candidates", "n": len(candidates), "n_parsed": len(parsed)}])
    if not candidates:
        result.state = "not_detected"
        result.reasons.append("recogniser returned no candidates")
        return result
    if not parsed:
        result.raw_text = candidates[0].text
        result.reasons.append(f"no candidate valid; top-1 error: {candidates[0].parse_error}")
        return finalize(result, thresholds)
    best = max(parsed, key=lambda c: c.score or 0)
    result.raw_text, result.value_normalised, result.confidence = best.text, best.parsed, best.score
    if best.meta["rank"]:
        result.reasons.append(f"top-1 invalid ({candidates[0].parse_error}); chose rank {best.meta['rank']}")
    if best.meta.get("normalisation"):
        result.provenance.append({"step": f"{field}.normalise", "applied": best.meta["normalisation"]})
    return finalize(result, thresholds)


def read_ifsc(candidates: list[Candidate], thresholds: Thresholds, master_csv: str | None = None,
              model_ids: list[str] | None = None, provenance: list[dict] | None = None) -> ReadResult:
    def parse(text: str):  # noqa: ANN202
        p = parse_ifsc(text)
        return p.ifsc, p.reason, p.corrections

    result = _select("ifsc", candidates, parse, thresholds, model_ids, provenance)
    result.evidence.append(ifsc_lookup_evidence(result.value_normalised if isinstance(result.value_normalised, str) else None, master_csv))
    return result


def parse_account_number(text: str) -> tuple[str | None, str | None, list[str]]:
    t = re.sub(r"(?i)^(a/?c|acc(oun)?t?)\s*(no\.?|number)?[:.]?", "", (text or "").strip())
    t = re.sub(r"[\s\-.]", "", t)
    fixed = "".join(TO_DIGIT.get(ch.upper(), ch) for ch in t)
    notes = [f"look-alikes {t!r}->{fixed!r}"] if fixed != t else []
    if not re.fullmatch(r"\d{9,18}", fixed):
        return None, f"not 9-18 digits: {fixed!r}", notes
    return fixed, None, notes


def read_account_number(candidates: list[Candidate], thresholds: Thresholds, model_ids: list[str] | None = None,
                        provenance: list[dict] | None = None, max_repeat_run: int = 3) -> ReadResult:
    """Account number read. Guard: a value containing a run of more than ``max_repeat_run`` identical digits is
    never ``confident`` — the printed recogniser was observed to miscount long runs (e.g. 900000000003 read
    as 9000000003 at 0.94 confidence), a pattern synthetic calibration data rarely contains."""
    r = _select("account_number", candidates, parse_account_number, thresholds, model_ids, provenance)
    v = r.value_normalised
    if isinstance(v, str) and re.search(r"(\d)\1{%d,}" % max_repeat_run, v):
        if r.state == "confident":
            r.state = "uncertain"
        r.reasons.append(f"contains a run of > {max_repeat_run} identical digits: recogniser may miscount repeats (capped at uncertain)")
    return r


def read_bank_block(candidates: list[Candidate], thresholds: Thresholds, model_ids: list[str] | None = None,
                    provenance: list[dict] | None = None) -> ReadResult:
    def parse(text: str):  # noqa: ANN202
        t = " ".join((text or "").split())
        return (t or None), (None if t else "empty"), []

    return _select("bank_block", candidates, parse, thresholds, model_ids, provenance)
