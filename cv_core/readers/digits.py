"""Single-digit recogniser for date boxes (small CNN, registry-verified weights).

Preprocessing is shared by training and inference: grayscale cell -> Otsu ink mask -> drop thin
box-border remnants touching the edges -> crop to ink -> scale longest side to 20 px -> centre in
28x28 (MNIST convention: ink = 1.0, background = 0.0).
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from cv_core.model_registry import ModelRegistry

DIGIT_TASK = "date_digit_cnn"
SIZE = 28


def normalise_digit(cell: np.ndarray) -> np.ndarray:
    gray = cell if cell.ndim == 2 else cv2.cvtColor(cell, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    h, w = ink.shape
    n, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    keep = np.zeros_like(ink)
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        touches = x == 0 or y == 0 or x + bw >= w or y + bh >= h
        thin_line = (bw > 0.8 * w and bh < 0.15 * h) or (bh > 0.8 * h and bw < 0.15 * w)
        if area < max(4, 0.002 * h * w) or (touches and thin_line):
            continue  # specks and box-border remnants
        keep[labels == i] = 255
    ys, xs = np.where(keep > 0)
    out = np.zeros((SIZE, SIZE), np.float32)
    if len(xs) == 0:
        return out
    crop = keep[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.float32) / 255.0
    ch, cw = crop.shape
    s = 20.0 / max(ch, cw)
    nh, nw = max(1, round(ch * s)), max(1, round(cw * s))
    small = cv2.resize(crop, (nw, nh), interpolation=cv2.INTER_AREA)
    y0, x0 = (SIZE - nh) // 2, (SIZE - nw) // 2
    out[y0:y0 + nh, x0:x0 + nw] = small
    return out


def build_model():  # noqa: ANN201
    import torch.nn as nn

    return nn.Sequential(
        nn.Conv2d(1, 32, 3, padding=1), nn.ReLU(), nn.BatchNorm2d(32),
        nn.Conv2d(32, 64, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2), nn.BatchNorm2d(64),
        nn.Conv2d(64, 64, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2), nn.Dropout(0.25),
        nn.Flatten(), nn.Linear(64 * 7 * 7, 128), nn.ReLU(), nn.Dropout(0.3), nn.Linear(128, 10),
    )


class DigitRecognizer:
    def __init__(self, weights: str | Path, model_ref: dict | None = None, device: str | None = None) -> None:
        import torch

        self.device = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
        self.model = build_model()
        state = torch.load(weights, map_location="cpu", weights_only=True)
        self.model.load_state_dict(state["model_state_dict"] if "model_state_dict" in state else state)
        self.model.to(self.device).eval()
        self.model_ref = model_ref or {"model_id": "date-digit-cnn", "path": str(weights)}

    @classmethod
    def from_registry(cls, registry: ModelRegistry | str | Path = "models/registry.json", device: str | None = None) -> "DigitRecognizer":
        reg = registry if isinstance(registry, ModelRegistry) else ModelRegistry(registry)
        entry = reg.get_active(DIGIT_TASK)
        if entry is None:
            raise FileNotFoundError(f"no active '{DIGIT_TASK}' model in {reg.path}")
        path = reg.verified_path(entry)  # sha256 verified before loading
        return cls(path, {"model_id": entry.id, "version": entry.version, "sha256": entry.sha256}, device)

    def probabilities(self, cells: list[np.ndarray]) -> np.ndarray:
        """(n, 10) softmax probabilities."""
        import torch

        if not cells:
            return np.zeros((0, 10), np.float32)
        x = torch.from_numpy(np.stack([normalise_digit(c) for c in cells])[:, None]).to(self.device)
        with torch.inference_mode():
            return torch.softmax(self.model(x).float(), dim=1).cpu().numpy()

    def options(self, cells: list[np.ndarray], top: int = 3) -> list[list[tuple[str, float]]]:
        """Per cell, the top-``top`` (digit, probability) options, best first."""
        p = self.probabilities(cells)
        return [[(str(int(d)), float(row[d])) for d in np.argsort(-row)[:top]] for row in p]
