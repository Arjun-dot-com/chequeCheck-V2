"""Public signature datasets: loaders (CEDAR, BHSig260), writer-independent split, pair construction.

Supported layouts (case-insensitive file names):

CEDAR (http://www.cedar.buffalo.edu/NIJ/data/signatures.rar, extracted):
    <root>/full_org/original_<writer>_<n>.png
    <root>/full_forg/forgeries_<writer>_<n>.png

BHSig260 (Bengali + Hindi):
    <root>/<Bengali|Hindi>/<writer>/<B|H>-S-<writer>-G-<n>.tif   (genuine)
    <root>/<Bengali|Hindi>/<writer>/<B|H>-S-<writer>-F-<n>.tif   (forged)

Pairs (label convention of the V1 ContrastiveLoss): 0 = genuine/genuine (same writer),
1 = genuine/forged (same writer) or genuine/genuine of another writer.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
from pydantic import BaseModel

IMG_EXT = {".png", ".tif", ".tiff", ".jpg", ".jpeg", ".bmp"}
CEDAR_RE = re.compile(r"^(original|forgeries)_(\d+)_(\d+)$", re.IGNORECASE)
BHSIG_RE = re.compile(r"^([BH])-S-(\d+)-([GF])-(\d+)$", re.IGNORECASE)


class SigSample(BaseModel):
    dataset: str
    writer: str  # globally unique, e.g. "cedar:12", "bhsig-H:101"
    path: str
    genuine: bool


def load_cedar(root: str | Path) -> list[SigSample]:
    out: list[SigSample] = []
    for p in Path(root).rglob("*"):
        if p.suffix.lower() not in IMG_EXT:
            continue
        m = CEDAR_RE.match(p.stem)
        if m:
            out.append(SigSample(dataset="cedar", writer=f"cedar:{int(m.group(2))}", path=str(p),
                                 genuine=m.group(1).lower() == "original"))
    return out


def load_bhsig(root: str | Path) -> list[SigSample]:
    out: list[SigSample] = []
    for p in Path(root).rglob("*"):
        if p.suffix.lower() not in IMG_EXT:
            continue
        m = BHSIG_RE.match(p.stem)
        if m:
            out.append(SigSample(dataset="bhsig260", writer=f"bhsig-{m.group(1).upper()}:{int(m.group(2))}", path=str(p),
                                 genuine=m.group(3).upper() == "G"))
    return out


def load_any(roots: list[str | Path]) -> list[SigSample]:
    samples: list[SigSample] = []
    for r in roots:
        if Path(r).exists():
            samples += load_cedar(r) + load_bhsig(r)
    # de-duplicate paths (a root may contain both layouts' parent)
    seen: set[str] = set()
    return [s for s in samples if not (s.path in seen or seen.add(s.path))]  # type: ignore[func-returns-value]


def writer_split(samples: list[SigSample], seed: int, frac_val: float = 0.15, frac_test: float = 0.2) -> dict[str, list[str]]:
    """Writer-independent split: every writer lands in exactly one of train/val/test."""
    writers = sorted({s.writer for s in samples})
    rng = np.random.default_rng(seed)
    rng.shuffle(writers)
    n = len(writers)
    n_test, n_val = max(1, round(n * frac_test)), max(1, round(n * frac_val))
    return {"test": writers[:n_test], "val": writers[n_test:n_test + n_val], "train": writers[n_test + n_val:]}


def make_pairs(samples: list[SigSample], writers: list[str], rng: np.random.Generator,
               max_genuine_per_writer: int = 60) -> list[tuple[str, str, int, str]]:
    """Balanced pairs for the given writers: (path_a, path_b, label, kind) with kind in
    'genuine' (label 0), 'skilled_forgery' / 'other_writer' (label 1)."""
    by_w: dict[str, dict[bool, list[str]]] = {}
    for s in samples:
        if s.writer in writers:
            by_w.setdefault(s.writer, {True: [], False: []})[s.genuine].append(s.path)
    pairs: list[tuple[str, str, int, str]] = []
    wl = sorted(by_w)
    for w in wl:
        gen, forg = by_w[w][True], by_w[w][False]
        if len(gen) < 2:
            continue
        gg = [(gen[i], gen[j]) for i in range(len(gen)) for j in range(i + 1, len(gen))]
        rng.shuffle(gg)
        gg = gg[:max_genuine_per_writer]
        pairs += [(a, b, 0, "genuine") for a, b in gg]
        n_neg = len(gg)
        n_forg = min(len(forg) * len(gen), (n_neg + 1) // 2) if forg else 0
        for _ in range(n_forg):  # skilled forgeries of this writer
            pairs.append((gen[int(rng.integers(len(gen)))], forg[int(rng.integers(len(forg)))], 1, "skilled_forgery"))
        others = [o for o in wl if o != w]
        for _ in range(n_neg - n_forg):  # random forgeries: another writer's genuine signature
            o = others[int(rng.integers(len(others)))] if others else None
            if o and by_w[o][True]:
                pairs.append((gen[int(rng.integers(len(gen)))], by_w[o][True][int(rng.integers(len(by_w[o][True])))], 1, "other_writer"))
    rng.shuffle(pairs)
    return pairs
