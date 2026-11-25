"""Field-level metrics: exact match, CER, coverage, accuracy-when-confident, silent errors, ECE."""

from __future__ import annotations

import unicodedata
from collections import Counter, defaultdict

from pydantic import BaseModel, Field

from synth.schema import ChequeGT

from .schema import ChequePrediction, FieldPrediction

DETECTED = ("confident", "uncertain")
NOT_DETECTED = FieldPrediction(state="not_detected")


def canonical(text: str | None, field: str) -> str:
    """Comparison form: NFKC, upper-case, whitespace collapsed; date -> digits only."""
    if text is None:
        return ""
    t = unicodedata.normalize("NFKC", text).upper()
    if field == "date":
        return "".join(ch for ch in t if ch.isdigit())
    return " ".join(t.split())


def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def cer(pred: str, gt: str) -> float:
    return levenshtein(pred, gt) / max(1, len(gt))


def ece(confs: list[float], correct: list[bool], n_bins: int = 10) -> float | None:
    if not confs:
        return None
    bins: dict[int, list[tuple[float, bool]]] = defaultdict(list)
    for c, ok in zip(confs, correct):
        bins[min(n_bins - 1, int(c * n_bins))].append((c, ok))
    total = len(confs)
    err = 0.0
    for items in bins.values():
        avg_c = sum(c for c, _ in items) / len(items)
        acc = sum(ok for _, ok in items) / len(items)
        err += len(items) / total * abs(avg_c - acc)
    return err


class Item(BaseModel):
    """One (cheque, field) comparison."""

    image_id: str
    state: str
    correct: bool
    cer: float | None = None
    confidence: float | None = None
    calibrated: object = False
    gt_font: str | None = None


class FieldStats(BaseModel):
    n: int
    states: dict[str, int]
    detected_rate: float
    exact_match: float
    cer_mean: float | None = None
    coverage: float  # share marked confident
    accuracy_when_confident: float | None
    silent_error_rate: float | None = None  # only for critical fields
    ece: float | None = None
    n_with_confidence: int = 0
    calibration_flags: dict[str, int] = Field(default_factory=dict)
    exact_by_font: dict[str, float] = Field(default_factory=dict)


def summarise(items: list[Item], critical: bool, n_bins: int, with_cer: bool) -> FieldStats:
    n = len(items)
    states = Counter(i.state for i in items)
    conf_items = [i for i in items if i.state == "confident"]
    scored = [i for i in items if i.confidence is not None and i.state in DETECTED]
    by_font: dict[str, list[bool]] = defaultdict(list)
    for i in items:
        if i.gt_font:
            by_font[i.gt_font].append(i.correct)
    return FieldStats(
        n=n,
        states=dict(states),
        detected_rate=sum(states[s] for s in DETECTED) / n if n else 0.0,
        exact_match=sum(i.correct for i in items) / n if n else 0.0,
        cer_mean=(sum(i.cer for i in items if i.cer is not None) / n) if (with_cer and n) else None,
        coverage=len(conf_items) / n if n else 0.0,
        accuracy_when_confident=(sum(i.correct for i in conf_items) / len(conf_items)) if conf_items else None,
        silent_error_rate=(sum(not i.correct for i in conf_items) / n if n else 0.0) if critical else None,
        ece=ece([i.confidence for i in scored], [i.correct for i in scored], n_bins),  # type: ignore[misc]
        n_with_confidence=len(scored),
        calibration_flags=dict(Counter(str(i.calibrated) for i in scored)),
        exact_by_font={f: sum(v) / len(v) for f, v in sorted(by_font.items())},
    )


def _find_normalised(pred: ChequePrediction | None, key: str, carrier: str, strict: bool = False) -> FieldPrediction:
    """Normalised value from the carrier field, else (unless strict) any detected field that carries the key."""
    if pred is None:
        return NOT_DETECTED
    order = [carrier] if strict else [carrier] + [f for f in pred.fields if f != carrier]
    for name in order:
        fp = pred.fields.get(name)
        if fp is not None and fp.state in DETECTED and fp.normalised.get(key) is not None:
            return fp
    return NOT_DETECTED


def evaluate_group(gts: list[ChequeGT], preds: dict[str, ChequePrediction], cfg: dict) -> dict:
    critical = set(cfg["critical_fields"])
    n_bins = int(cfg.get("ece_bins", 10))
    text_items: dict[str, list[Item]] = defaultdict(list)
    norm_items: dict[str, list[Item]] = defaultdict(list)
    cheques_with_silent = 0
    missing = 0
    for gt in gts:
        pred = preds.get(gt.image_id)
        if pred is None:
            missing += 1
        silent = False
        for field in cfg["text_fields"]:
            g = gt.fields.get(field)
            if g is None or g.text is None:
                continue
            fp = pred.fields.get(field, NOT_DETECTED) if pred else NOT_DETECTED
            detected = fp.state in DETECTED and fp.value is not None
            cg = canonical(g.text, field)
            cp = canonical(fp.value, field) if detected else ""
            ok = detected and cp == cg
            text_items[field].append(Item(image_id=gt.image_id, state=fp.state, correct=ok, cer=cer(cp, cg),
                                          confidence=fp.confidence, calibrated=fp.calibrated,
                                          gt_font=g.font if g.handwritten else None))
            if field in critical and fp.state == "confident" and not ok:
                silent = True
        for name, carrier in cfg["normalised_fields"].items():
            key, strict = name.split("@")[0], "@" in name
            g = gt.fields.get(carrier)
            if g is None or g.normalised.get(key) is None:
                continue
            fp = _find_normalised(pred, key, carrier, strict)
            ok = fp.state in DETECTED and fp.normalised.get(key) == g.normalised[key]
            norm_items[name].append(Item(image_id=gt.image_id, state=fp.state, correct=ok,
                                         confidence=fp.confidence, calibrated=fp.calibrated))
            if name in critical and fp.state == "confident" and not ok:
                silent = True
        cheques_with_silent += silent
    return {
        "n_cheques": len(gts),
        "missing_predictions": missing,
        "fields": {f: summarise(v, f in critical, n_bins, True).model_dump() for f, v in text_items.items()},
        "normalised": {k: summarise(v, k in critical, n_bins, False).model_dump() for k, v in norm_items.items()},
        "cheque_level": {
            "silent_error_cheque_rate": cheques_with_silent / len(gts) if gts else None,
            "definition": "share of cheques with >=1 critical field marked confident but wrong",
        },
    }
