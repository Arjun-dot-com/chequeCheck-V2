"""V1-compatible ROI extractor, now backed by the V2 FieldDetector.

V1 loaded an untrained 7-class YOLO directly, kept the *last* box per class
and detected on the original image while deskew ran on a different copy.
This wrapper delegates to ``FieldDetector`` (registry-verified weights,
best box per class, same geometry for detection and cropping, template
fallback) and keeps a V1-style ``extract_all`` for existing callers.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .field_detector import FieldDetection, FieldDetector
from .geometry import PreparedImage, prepare_image

DEFAULT_REGISTRY = Path(__file__).resolve().parents[1] / "models" / "registry.json"


class ROIExtractor:
    def __init__(self, registry_path: str | Path | None = None, device: str | None = None,
                 detector: FieldDetector | None = None) -> None:
        """Load the ACTIVE field detector from the model registry (sha256 verified)."""
        self.detector = detector or FieldDetector.from_registry(registry_path or DEFAULT_REGISTRY, device=device)

    def detect(self, image: PreparedImage | np.ndarray) -> dict[str, FieldDetection]:
        prepared = image if isinstance(image, PreparedImage) else prepare_image(image)
        return self.detector.detect(prepared)

    def extract_all(self, image: PreparedImage | np.ndarray, include_fallback: bool = False) -> dict[str, np.ndarray]:
        """{V2 class name: crop}. Template-fallback crops only when ``include_fallback``."""
        return {
            name: det.crop
            for name, det in self.detect(image).items()
            if det.crop.size and (include_fallback or det.source == "detector")
        }
