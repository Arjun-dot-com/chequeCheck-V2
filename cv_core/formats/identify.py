"""Cheque FORMAT identification from printed-layout evidence (no OCR, no file names, no bank-name reading).

Formats
-------
* ``cts2010_synthetic`` - the project's CTS-2010-style leaves (synthetic generator + printed templates; fictional banks)
* ``idrbt``             - real bank leaves of the IDRBT dataset (Axis, Canara, ICICI, Syndicate layouts)
* ``unknown``           - anything that does not match a known layout closely enough (never silently CTS-2010)

Method (explainable, cheap, CPU)
--------------------------------
1. locate the leaf: bright paper on a darker surface (contour), else the whole image (flat scans);
2. take the PRINTED HEADER BAND of the leaf (top 20 %, left 70 %: logo, bank name/address, IFSC line - the date boxes
   and handwriting lines are excluded) and the leaf's background tint;
3. fingerprint = deskewed leaf, header-band EDGE grid (gradient magnitude; robust to tint and ink colour) + tint;
4. nearest neighbour (shift-tolerant correlation minus tint distance) against REFERENCE fingerprints of known layouts (an index built from
   designated reference leaves, versioned and sha256-registered like a model);
5. decision: the nearest layout's format if  similarity >= ``min_similarity``  AND  (similarity - best similarity of any
   OTHER format) >= ``min_margin``; otherwise ``unknown``. Thresholds are chosen on a dev split (eval/format_eval.py).

Confidence: the result carries the raw nearest-neighbour SIMILARITY and MARGIN (measurements, not probabilities) and
the thresholds they were compared with. No probability is invented.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

import cv2
import numpy as np
from pydantic import BaseModel, Field

FORMATS = ("cts2010_synthetic", "idrbt")
Format = Literal["cts2010_synthetic", "idrbt", "unknown"]
BAND = (0.0, 0.0, 0.70, 0.20)        # x1, y1, x2, y2 of the header band, as fractions of the leaf
GRID = (160, 22)                      # fingerprint grid (w, h)
TINT_WEIGHT = 1.0                     # penalty per unit of background-tint distance (tint values are 0..1)


class FormatResult(BaseModel):
    format: Format
    status: Literal["identified", "unknown", "manual", "unavailable"]
    layout: str | None = None              # nearest reference layout, e.g. "idrbt/axis", "cts2010_synthetic/kaveri_lantern_bank"
    similarity: float | None = None        # cosine similarity to that layout's nearest reference (measurement)
    margin: float | None = None            # similarity minus best similarity of any OTHER format
    thresholds: dict[str, float] = Field(default_factory=dict)
    selection: Literal["automatic", "manual"] = "automatic"
    automatic_prediction: dict | None = None   # kept when a person overrides the automatic result
    method: str = "header-band layout fingerprint, nearest neighbour"
    index_version: str | None = None
    index_sha256: str | None = None
    leaf_locator: str | None = None
    top: list[dict] = Field(default_factory=list)  # best similarity per layout (evidence), highest first
    reasons: list[str] = Field(default_factory=list)


def locate_leaf(img: np.ndarray) -> tuple[tuple[int, int, int, int], str]:
    from cv_core.field_detector import page_rect_from_contour

    h, w = img.shape[:2]
    r = page_rect_from_contour(img, 0.25)
    if r is not None:
        x1, y1, x2, y2 = (int(v) for v in r)
        if (x2 - x1) / max(1, y2 - y1) > 1.6:  # plausible landscape leaf
            return (x1, y1, x2, y2), "page_contour"
    return (0, 0, w, h), "full_image"


def fingerprint(img_bgr: np.ndarray) -> tuple[np.ndarray, str]:
    """Deskewed leaf -> header-band EDGE grid (gradient magnitude, robust to tint/brightness/ink colour) + tint vector.
    Returned flat: GRID[1]*GRID[0] band cells followed by 3 tint values."""
    from cv_core.geometry import prepare_image

    img = prepare_image(img_bgr, deskew=True).image
    (x1, y1, x2, y2), how = locate_leaf(img)
    leaf = img[y1:y2, x1:x2]
    lh, lw = leaf.shape[:2]
    bx1, by1, bx2, by2 = int(BAND[0] * lw), int(BAND[1] * lh), int(BAND[2] * lw), int(BAND[3] * lh)
    gray = cv2.cvtColor(leaf[by1:by2, bx1:bx2], cv2.COLOR_BGR2GRAY).astype(np.float32)
    gray = cv2.resize(gray, (GRID[0] * 4, GRID[1] * 4), interpolation=cv2.INTER_AREA)
    mag = cv2.magnitude(cv2.Sobel(gray, cv2.CV_32F, 1, 0), cv2.Sobel(gray, cv2.CV_32F, 0, 1))
    band = cv2.resize(mag, GRID, interpolation=cv2.INTER_AREA)
    band = np.sqrt(band)  # compress dynamic range: thin print and bold logos both count
    band -= band.mean()
    band /= np.linalg.norm(band) + 1e-6
    hsv = cv2.cvtColor(cv2.resize(leaf, (200, 90), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HSV).reshape(-1, 3).astype(np.float32)
    bright = hsv[hsv[:, 2] > 150]  # paper background, not ink
    if len(bright) < 50:
        bright = hsv
    hue = bright[:, 0] / 180.0 * 2 * np.pi
    sat = bright[:, 1] / 255.0
    tint = np.array([float(np.mean(np.cos(hue) * sat)), float(np.mean(np.sin(hue) * sat)), float(np.mean(sat))], np.float32)
    return np.concatenate([band.flatten(), tint]), how


def _shift_sim(a: np.ndarray, b: np.ndarray, max_dx: int = 6, max_dy: int = 6) -> float:
    """Best normalised correlation of two band grids over small shifts (leaf location is never pixel-exact)."""
    best = -1.0
    h, w = a.shape
    for dy in range(-max_dy, max_dy + 1):
        for dx in range(-max_dx, max_dx + 1):
            aa = a[max(0, dy):h + min(0, dy), max(0, dx):w + min(0, dx)]
            bb = b[max(0, -dy):h + min(0, -dy), max(0, -dx):w + min(0, -dx)]
            aa = aa - aa.mean()
            bb = bb - bb.mean()
            s = float((aa * bb).sum() / (np.sqrt((aa * aa).sum() * (bb * bb).sum()) + 1e-9))
            best = max(best, s)
    return best


def similarity(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / ((np.linalg.norm(a) * np.linalg.norm(b)) + 1e-9))


class FormatIndex(BaseModel):
    model_config = {"arbitrary_types_allowed": True}
    version: str
    layouts: list[str]                     # per reference row
    vectors: np.ndarray                    # (n, d)
    references: list[dict] = Field(default_factory=list)  # {layout, source, sha256}
    min_similarity: float
    min_margin: float
    sha256: str | None = None

    def save(self, path: Path) -> str:
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(path, vectors=self.vectors, meta=json.dumps({
            "version": self.version, "layouts": self.layouts, "references": self.references,
            "min_similarity": self.min_similarity, "min_margin": self.min_margin, "grid": GRID, "band": BAND,
            "tint_weight": TINT_WEIGHT}))
        return hashlib.sha256(path.read_bytes()).hexdigest()

    @classmethod
    def load(cls, path: Path) -> "FormatIndex":
        d = np.load(path, allow_pickle=False)
        meta = json.loads(str(d["meta"]))
        if tuple(meta["grid"]) != GRID or tuple(meta["band"]) != BAND:
            raise ValueError(f"format index {path} was built with a different fingerprint definition")
        return cls(version=meta["version"], layouts=meta["layouts"], vectors=d["vectors"], references=meta["references"],
                   min_similarity=meta["min_similarity"], min_margin=meta["min_margin"],
                   sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest())


def family(layout: str) -> str:
    return layout.split("/", 1)[0]


class FormatIdentifier:
    TASK = "format_identifier"

    def __init__(self, index: FormatIndex) -> None:
        self.index = index

    @classmethod
    def from_registry(cls, registry: str | Path = "models/registry.json") -> "FormatIdentifier":
        from cv_core.model_registry import ModelRegistry

        reg = ModelRegistry(registry)
        entry = reg.get_active(cls.TASK)
        if entry is None:
            raise FileNotFoundError(f"no active '{cls.TASK}' in {reg.path} - run: python -m eval.format_eval --build")
        return cls(FormatIndex.load(reg.verified_path(entry)))

    def scores(self, vec: np.ndarray) -> dict[str, float]:
        """Best similarity per reference layout: shift-tolerant edge-grid correlation, minus a tint distance penalty."""
        n = GRID[0] * GRID[1]
        a, ta = vec[:n].reshape(GRID[1], GRID[0]), vec[n:]
        best: dict[str, float] = {}
        for lay, ref in zip(self.index.layouts, self.index.vectors):
            s = _shift_sim(a, ref[:n].reshape(GRID[1], GRID[0])) - TINT_WEIGHT * float(np.linalg.norm(ta - ref[n:]))
            best[lay] = max(best.get(lay, -9.0), s)
        return best

    def identify(self, image_bgr: np.ndarray) -> FormatResult:
        vec, how = fingerprint(image_bgr)
        best = self.scores(vec)
        ranked = sorted(best.items(), key=lambda kv: -kv[1])
        lay, sim = ranked[0]
        other = max((s for l2, s in ranked if family(l2) != family(lay)), default=-1.0)
        margin = sim - other
        th = {"min_similarity": self.index.min_similarity, "min_margin": self.index.min_margin}
        res = FormatResult(format="unknown", status="unknown", layout=lay, similarity=round(sim, 4), margin=round(margin, 4),
                           thresholds=th, index_version=self.index.version, index_sha256=self.index.sha256, leaf_locator=how,
                           top=[{"layout": l2, "similarity": round(s, 4)} for l2, s in ranked[:5]])
        if sim < self.index.min_similarity:
            res.reasons.append(f"nearest layout {lay} similarity {sim:.3f} < {self.index.min_similarity:.3f}: no known layout matches")
        elif margin < self.index.min_margin:
            res.reasons.append(f"margin {margin:.3f} < {self.index.min_margin:.3f}: known formats are not separable for this image")
        else:
            res.format, res.status = family(lay), "identified"  # type: ignore[assignment]
            res.reasons.append(f"nearest layout {lay} (similarity {sim:.3f} >= {self.index.min_similarity:.3f}, "
                               f"margin {margin:.3f} >= {self.index.min_margin:.3f})")
        return res


def manual(selected: str, automatic: FormatResult | None) -> FormatResult:
    """A person chose the format. The automatic result (if any) is kept as evidence, never discarded."""
    if selected not in FORMATS:
        raise ValueError(f"unknown format {selected!r}; expected one of {FORMATS}")
    return FormatResult(format=selected, status="manual", selection="manual",  # type: ignore[arg-type]
                        automatic_prediction=automatic.model_dump(exclude={"automatic_prediction"}) if automatic else None,
                        method="manual selection at upload", reasons=["format selected by the uploader"])


def unavailable(reason: str) -> FormatResult:
    return FormatResult(format="unknown", status="unavailable", reasons=[reason], method="none")
