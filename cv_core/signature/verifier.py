"""Signature verifier (Siamese embedding distance) with registry-verified weights and calibrated bands.

Bands (distances; lower = more similar):  d <= t_low -> match;  d > t_high -> mismatch;  else uncertain.
Thresholds come from config/thresholds.yaml ``signature`` (chosen on public-dataset VALIDATION signers).
This is a visual similarity signal, not a forensic or legal finding.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import numpy as np
import yaml
from pydantic import BaseModel

from cv_core.model_registry import ModelEntry, ModelRegistry

from .preprocess import normalise_signature

SIGNATURE_TASK = "signature_verifier"
Band = Literal["match", "uncertain", "mismatch"]


class SignatureThresholds(BaseModel):
    t_low: float
    t_high: float
    calibration: str
    run_id: str | None = None
    dataset: str | None = None

    @classmethod
    def load(cls, path: str | Path = Path(__file__).resolve().parents[2] / "config" / "thresholds.yaml") -> "SignatureThresholds | None":
        doc = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        s = doc.get("signature")
        return cls(**s) if s else None

    def band(self, d: float) -> Band:
        if d <= self.t_low:
            return "match"
        if d > self.t_high:
            return "mismatch"
        return "uncertain"


class SignatureVerifier:
    def __init__(self, weights: str | Path, thresholds: SignatureThresholds, model_ref: dict | None = None,
                 device: str | None = None) -> None:
        import torch

        from cv_core.snn_model import SiameseNetwork, SNNVerifier

        self.device = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
        self.model = SiameseNetwork()
        self.model.load_state_dict(SNNVerifier._load_state_dict(Path(weights)), strict=True)
        self.model.to(self.device).eval()
        self.thresholds = thresholds
        self.model_ref = model_ref or {"model_id": "signature-snn", "path": str(weights)}

    @classmethod
    def from_registry(cls, registry: ModelRegistry | str | Path = "models/registry.json",
                      thresholds_path: str | Path | None = None, device: str | None = None) -> "SignatureVerifier":
        reg = registry if isinstance(registry, ModelRegistry) else ModelRegistry(registry)
        entry: ModelEntry | None = reg.get_active(SIGNATURE_TASK)
        if entry is None:
            raise FileNotFoundError(f"no active '{SIGNATURE_TASK}' model in {reg.path}")
        path = reg.verified_path(entry)  # sha256 checked before loading
        th = SignatureThresholds.load(thresholds_path) if thresholds_path else SignatureThresholds.load()
        if th is None:
            raise ValueError("signature thresholds missing from thresholds.yaml")
        return cls(path, th, {"model_id": entry.id, "version": entry.version, "sha256": entry.sha256}, device)

    def embed(self, images: list[np.ndarray]) -> np.ndarray:
        import torch

        x = torch.from_numpy(np.stack([normalise_signature(i) for i in images])[:, None]).to(self.device)
        with torch.inference_mode():
            return self.model.forward_once(x).float().cpu().numpy()

    def distances(self, query: np.ndarray, refs: list[np.ndarray]) -> list[float]:
        e = self.embed([query] + refs)
        return [float(np.linalg.norm(e[0] - r)) for r in e[1:]]
