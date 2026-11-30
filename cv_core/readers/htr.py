"""TrOCR recognition engine with beam-search candidates and model-derived scores.

Score of a candidate = exp(length-normalised log-probability) from beam search
(``sequences_scores`` with ``length_penalty=1.0`` is sum(log p) / length), i.e. the
geometric-mean per-token probability. It is a model score, NOT a calibrated
probability of correctness — thresholds are calibrated separately.
"""

from __future__ import annotations

import itertools
import math
from typing import Any

import cv2
import numpy as np
from PIL import Image

from .base import Candidate


def resolve_device(device: str = "auto") -> str:
    import torch

    if device == "auto":
        return "cuda" if torch.cuda.is_available() else "cpu"
    return device


def to_pil_rgb(crop: np.ndarray) -> Image.Image:
    if crop.ndim == 2:
        rgb = cv2.cvtColor(crop, cv2.COLOR_GRAY2RGB)
    elif crop.shape[2] == 4:
        rgb = cv2.cvtColor(crop, cv2.COLOR_BGRA2RGB)
    else:
        rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
    return Image.fromarray(np.ascontiguousarray(rgb))


def _valley_cut(profile: np.ndarray, valley_ratio: float = 0.45) -> int | None:
    """Row to split two handwritten lines whose ascenders/descenders touch (no blank row between them).

    Looks for the deepest point of the smoothed ink profile in the middle 30-70% of the crop and accepts it
    only if it is well below the ink peaks on BOTH sides (valley <= ratio x the smaller peak)."""
    h = len(profile)
    if h < 30:
        return None
    k = max(3, h // 25) | 1
    sm = np.convolve(profile, np.ones(k) / k, mode="same")
    lo, hi = int(h * 0.3), int(h * 0.7)
    cut = lo + int(np.argmin(sm[lo:hi]))
    top_peak, bot_peak = float(sm[:cut].max(initial=0)), float(sm[cut:].max(initial=0))
    if min(top_peak, bot_peak) <= 0 or sm[cut] > valley_ratio * min(top_peak, bot_peak):
        return None
    total = float(profile.sum())
    if total <= 0 or min(profile[:cut].sum(), profile[cut:].sum()) < 0.25 * total:
        return None  # one side is only stray ink / a ruled-line remnant: not a second line of writing
    return cut


def join_lines(images: list[np.ndarray]) -> np.ndarray:
    """Place line images side by side (common height, white gap) so a multi-line phrase is read as ONE line -
    this lets a phrase-level grammar constrain the whole amount instead of each fragment separately."""
    if len(images) == 1:
        return images[0]
    hgt = max(im.shape[0] for im in images)
    parts = []
    for im in images:
        im = im if im.ndim == 3 else cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
        s = hgt / im.shape[0]
        parts.append(cv2.resize(im, (max(1, int(im.shape[1] * s)), hgt)))
        parts.append(np.full((hgt, max(8, hgt // 2), 3), 255, np.uint8))
    return np.hstack(parts[:-1])


def line_images(crop: np.ndarray, bands: list[tuple[int, int]]) -> tuple[list[np.ndarray], str]:
    """Images of each text line. With blank gaps a line is a plain slice; when lines touch (valley split),
    every connected ink component is assigned WHOLE to the line holding most of its pixels, so descenders of
    one line never appear as fragments at the edge of the next (which a recogniser would read as a word)."""
    if len(bands) <= 1:
        return [crop], "single"
    gray = crop if crop.ndim == 2 else cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    _, inv = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    touching = any(a < bands[i - 1][1] + 2 for i, (a, _) in enumerate(bands) if i)
    if not touching and len(bands) > 1 and all(not inv[max(0, a - 1):a + 1].any() for a, _ in bands[1:]):
        return [crop[a:b] for a, b in bands], "slice"
    n, labels = cv2.connectedComponents(inv, connectivity=8)
    owner = np.zeros(n, int)
    for i in range(1, n):
        ys = np.nonzero(labels == i)[0]
        owner[i] = int(np.argmax([((ys >= a) & (ys < b)).sum() for a, b in bands]))
    out = []
    bg = np.full_like(crop, 255)
    for li, (a, b) in enumerate(bands):
        mine = np.isin(labels, [i for i in range(1, n) if owner[i] == li])
        img = np.where(mine[..., None] if crop.ndim == 3 else mine, crop, bg)
        ys = np.nonzero(mine.any(axis=1))[0]
        y0, y1 = (max(0, int(ys[0]) - 4), min(crop.shape[0], int(ys[-1]) + 5)) if len(ys) else (a, b)
        out.append(img[y0:y1])
    return out, "component_assignment"


def split_lines(crop: np.ndarray, ink_row_frac: float = 0.02, min_gap_rows: int = 4,
                min_line_height_frac: float = 0.12, valley: bool = False) -> list[tuple[int, int]]:
    """Horizontal projection profile -> list of (y0, y1) text-line bands. One band if no clear gap.

    ``valley=True``: when no blank gap separates lines, fall back to the profile valley (handwriting whose
    descenders touch the next line's ascenders); used for the amount in words."""
    h = crop.shape[0]
    gray = crop if crop.ndim == 2 else cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    _, inv = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    # suppress long horizontal printed rules (the "Rupees" lines) so they don't bridge or split lines
    rules = cv2.morphologyEx(inv, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(15, crop.shape[1] // 4), 1)))
    inv = cv2.subtract(inv, rules)
    profile = (inv > 0).mean(axis=1)
    ink = profile > ink_row_frac
    bands: list[tuple[int, int]] = []
    y = 0
    while y < h:
        if ink[y]:
            y0 = y
            gap = 0
            while y < h and (ink[y] or gap < min_gap_rows):
                gap = 0 if ink[y] else gap + 1
                y += 1
            bands.append((y0, max(y0 + 1, y - gap)))
        else:
            y += 1
    min_h = max(4, int(h * min_line_height_frac))
    bands = [b for b in bands if b[1] - b[0] >= min_h]
    if len(bands) <= 1 and valley:
        cut = _valley_cut(profile)
        if cut is not None:
            return [(0, cut), (cut, h)]
    if len(bands) <= 1:
        return [(0, h)]
    # extend bands to midpoints between them so descenders/ascenders are kept
    out: list[tuple[int, int]] = []
    for i, (a, b) in enumerate(bands):
        top = 0 if i == 0 else (bands[i - 1][1] + a) // 2
        bot = h if i == len(bands) - 1 else (b + bands[i + 1][0]) // 2
        out.append((top, bot))
    return out


class TrOCREngine:
    def __init__(self, model_id: str, device: str = "auto", fp16: bool = True, num_beams: int = 5,
                 num_return_sequences: int = 5, max_new_tokens: int = 48, length_penalty: float = 1.0) -> None:
        import torch
        from transformers import TrOCRProcessor, VisionEncoderDecoderModel

        self.model_id = model_id
        self.device = resolve_device(device)
        self.fp16 = bool(fp16 and self.device == "cuda")
        self.processor = TrOCRProcessor.from_pretrained(model_id)
        self.model = VisionEncoderDecoderModel.from_pretrained(model_id)
        self.model.to(self.device)
        if self.fp16:
            self.model.half()
        self.model.eval()
        self.dtype = torch.float16 if self.fp16 else torch.float32
        self.gen_kwargs: dict[str, Any] = dict(
            num_beams=num_beams, num_return_sequences=min(num_return_sequences, num_beams), max_new_tokens=max_new_tokens,
            length_penalty=length_penalty, early_stopping=True, output_scores=True, return_dict_in_generate=True,
        )
        self.model_ref = f"{model_id}@{self._revision()}"

    def _revision(self) -> str:
        try:
            from huggingface_hub import try_to_load_from_cache

            p = try_to_load_from_cache(self.model_id, "config.json")
            if isinstance(p, str):
                return p.replace("\\", "/").split("/snapshots/")[1].split("/")[0][:12]
        except Exception:  # noqa: BLE001 - provenance is best-effort; local dirs have no revision
            pass
        return "local"

    def recognize_batch(self, crops: list[np.ndarray], max_new_tokens: int | None = None,
                        constraint: str | None = None) -> list[list[Candidate]]:
        """Top-k candidates (text, score in [0,1], n_tokens) for each crop, best first.

        ``max_new_tokens`` overrides the config for short fields (e.g. single date digits) —
        a batch runs until its longest sequence ends, so short and long crops are batched apart.
        ``constraint`` ("words" | "figures" | "digits"): restrict beam search to the field's language
        (see readers/constrained.py). Scores stay the model's own (unrenormalised) sequence probabilities.
        """
        import torch

        if not crops:
            return []
        images = [to_pil_rgb(c) for c in crops]
        pixel_values = self.processor(images=images, return_tensors="pt").pixel_values.to(self.device, self.dtype)
        kwargs = dict(self.gen_kwargs)
        if max_new_tokens is not None:
            kwargs["max_new_tokens"] = max_new_tokens
        if constraint is not None:
            from .constrained import make_prefix_fn

            kwargs["prefix_allowed_tokens_fn"] = make_prefix_fn(self.processor.tokenizer, constraint)
        with torch.inference_mode():
            out = self.model.generate(pixel_values, **kwargs)
        k = self.gen_kwargs["num_return_sequences"]
        texts = self.processor.batch_decode(out.sequences, skip_special_tokens=True)
        scores = out.sequences_scores.float().cpu().numpy() if out.sequences_scores is not None else [None] * len(texts)
        pad_id = self.processor.tokenizer.pad_token_id
        lengths = [int((seq != pad_id).sum().item()) for seq in out.sequences]
        results: list[list[Candidate]] = []
        for i in range(len(crops)):
            cands: dict[str, Candidate] = {}
            for j in range(i * k, (i + 1) * k):
                text = " ".join(texts[j].split())
                s = None if scores[j] is None else float(min(1.0, math.exp(float(scores[j]))))
                if text not in cands or (s or 0) > (cands[text].score or 0):  # merge duplicate strings
                    cands[text] = Candidate(text=text, score=s, meta={"n_tokens": lengths[j], "log_score": None if scores[j] is None else float(scores[j]),
                                                                      "source": f"constrained:{constraint}" if constraint else "unconstrained"})
            results.append(sorted(cands.values(), key=lambda c: -(c.score or 0.0)))
        return results


def combine_lines(per_line: list[list[Candidate]], top_n: int = 10) -> list[Candidate]:
    """Join line candidates; joint score = token-weighted geometric mean of line scores."""
    if len(per_line) == 1:
        return per_line[0]
    combos: list[Candidate] = []
    for parts in itertools.product(*per_line):
        if any(p.score is None for p in parts):
            continue
        n = [max(1, int(p.meta.get("n_tokens", 1))) for p in parts]  # type: ignore[arg-type]
        log_mean = sum(ni * math.log(max(p.score, 1e-12)) for ni, p in zip(n, parts)) / sum(n)  # type: ignore[arg-type]
        combos.append(Candidate(text=" ".join(p.text for p in parts if p.text), score=math.exp(log_mean),
                                meta={"n_tokens": sum(n), "lines": [p.text for p in parts]}))
    combos.sort(key=lambda c: -(c.score or 0.0))
    seen: set[str] = set()
    out: list[Candidate] = []
    for c in combos:
        if c.text not in seen:
            seen.add(c.text)
            out.append(c)
        if len(out) >= top_n:
            break
    return out
