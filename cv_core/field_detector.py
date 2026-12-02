"""FieldDetector: YOLO field boxes on the prepared image + CTS-2010 template fallback.

* Detection and cropping use the SAME image (``PreparedImage.image``); every
  detection also carries its box mapped back to the original upload.
* Best box per class = highest confidence (V1 kept the *last* box above threshold).
* Missing classes get a template-fallback crop from ``config/profiles/cts2010.yaml``,
  marked ``source="template_fallback"`` (lower trust); confidence is None there,
  because no model scored it.
* Classes still missing -> not reported (callers treat them as not_detected).
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Literal, Protocol

import cv2
import numpy as np
import yaml
from pydantic import BaseModel, ConfigDict, Field

from .geometry import Box, PreparedImage, apply_affine_to_box, pad_and_clip
from .model_registry import ModelEntry, ModelRegistry

LOGGER = logging.getLogger(__name__)

FIELD_CLASSES: tuple[str, ...] = (
    "bank_block", "ifsc", "account_number", "payee", "amount_words",
    "amount_figures", "date", "signature", "micr_line",
)
DETECTOR_TASK = "field_detector"
DEFAULT_PROFILE = Path(__file__).resolve().parents[1] / "config" / "profiles" / "cts2010.yaml"


class RawBox(BaseModel):
    cls: str
    conf: float
    xyxy: Box


class DetectorBackend(Protocol):
    model_ref: dict

    def predict(self, image_bgr: np.ndarray) -> list[RawBox]: ...


class TemplateProfile(BaseModel):
    version: str
    regions: dict[str, tuple[float, float, float, float]]
    min_anchor_detections: int = 2
    page_contour_min_area_frac: float = 0.25

    @classmethod
    def load(cls, path: str | Path = DEFAULT_PROFILE) -> "TemplateProfile":
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        if "version" not in data:
            raise ValueError(f"{path}: profile must carry a version")
        return cls(**{k: v for k, v in data.items() if k in cls.model_fields})


class FieldDetection(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    field: str
    source: Literal["detector", "template_fallback"]
    box: Box  # tight box in prepared-image px
    crop_box: tuple[int, int, int, int]  # padded integer box actually cropped (prepared px)
    box_in_original: Box  # tight box mapped back to the uploaded image
    confidence: float | None  # detector score; None for template fallback
    crop: np.ndarray = Field(exclude=True, repr=False)
    crop_sha256: str
    provenance: dict = Field(default_factory=dict)


def crop_sha256(crop: np.ndarray) -> str:
    """sha256 of the PNG encoding of the crop (also the data/store/<sha256>.png name)."""
    ok, buf = cv2.imencode(".png", crop)
    if not ok:
        raise ValueError("could not PNG-encode crop")
    return hashlib.sha256(buf.tobytes()).hexdigest()


def best_per_class(boxes: list[RawBox], threshold: float) -> dict[str, RawBox]:
    best: dict[str, RawBox] = {}
    for b in boxes:
        if b.conf < threshold or b.xyxy[2] <= b.xyxy[0] or b.xyxy[3] <= b.xyxy[1]:
            continue
        if b.cls not in best or b.conf > best[b.cls].conf:
            best[b.cls] = b
    return best


def fit_leaf_from_detections(dets: dict[str, RawBox], regions: dict[str, tuple[float, float, float, float]],
                             min_anchors: int) -> tuple[float, float, float, float] | None:
    """Least-squares scale+offset per axis mapping normalised template coords -> image px.

    Uses the centres and extents of detected classes vs their template regions.
    Returns (sx, ox, sy, oy) so that x_px = sx * u + ox, y_px = sy * v + oy, or None.
    """
    us, xs, vs, ys = [], [], [], []
    for cls, b in dets.items():
        if cls not in regions:
            continue
        u1, v1, u2, v2 = regions[cls]
        x1, y1, x2, y2 = b.xyxy
        us += [u1, u2]; xs += [x1, x2]  # noqa: E702
        vs += [v1, v2]; ys += [y1, y2]  # noqa: E702
    if len(us) < 2 * min_anchors:
        return None
    sx, ox = np.polyfit(us, xs, 1)
    sy, oy = np.polyfit(vs, ys, 1)
    if sx <= 0 or sy <= 0:
        return None
    return float(sx), float(ox), float(sy), float(oy)


def page_rect_from_contour(image: np.ndarray, min_area_frac: float) -> Box | None:
    """Bounding rect of the largest bright region (paper on a darker surface), if big enough."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (7, 7), 0)
    _, th = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    contours, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    c = max(contours, key=cv2.contourArea)
    h, w = gray.shape
    if cv2.contourArea(c) < min_area_frac * w * h:
        return None
    x, y, bw, bh = cv2.boundingRect(c)
    if bw >= 0.98 * w and bh >= 0.98 * h:
        return None  # whole frame is "bright" -> no page edge evidence
    return float(x), float(y), float(x + bw), float(y + bh)


class FieldDetector:
    def __init__(self, backend: DetectorBackend | None, profile: TemplateProfile | None = None,
                 conf_threshold: float = 0.25, pad_px: int = 6, template_fallback: bool = True) -> None:
        if not 4 <= pad_px <= 8:
            raise ValueError("pad_px must be within 4..8 px")
        self.backend = backend
        self.profile = profile or TemplateProfile.load()
        self.conf_threshold = conf_threshold
        self.pad_px = pad_px
        self.template_fallback = template_fallback

    @classmethod
    def from_registry(cls, registry: ModelRegistry | str | Path = "models/registry.json", device: str | None = None,
                      **kwargs: object) -> "FieldDetector":
        reg = registry if isinstance(registry, ModelRegistry) else ModelRegistry(registry)
        entry = reg.get_active(DETECTOR_TASK)
        if entry is None:
            raise FileNotFoundError(f"no active '{DETECTOR_TASK}' model in {reg.path} — run train_detector.py")
        return cls(UltralyticsBackend(reg, entry, device=device), **kwargs)  # type: ignore[arg-type]

    # ------------------------------------------------------------------ main entry
    def detect(self, prepared: PreparedImage, profile: TemplateProfile | None = None) -> dict[str, FieldDetection]:
        """``profile``: template-fallback profile for this cheque's format (Phase 3). None = the detector's default
        CTS-2010 profile, i.e. exactly the original behaviour."""
        prof = profile or self.profile
        img = prepared.image
        h, w = img.shape[:2]
        raw = self.backend.predict(img) if self.backend is not None else []
        best = best_per_class(raw, self.conf_threshold)
        model_ref = getattr(self.backend, "model_ref", None)
        out: dict[str, FieldDetection] = {}
        for cls, b in best.items():
            out[cls] = self._make(prepared, cls, b.xyxy, "detector", b.conf, {
                "detector": model_ref, "detector_score": round(b.conf, 5), "threshold": self.conf_threshold,
                "n_candidates": sum(1 for r in raw if r.cls == cls)})
        missing = [c for c in prof.regions if c not in out]
        if missing and self.template_fallback:
            anchor, leaf = self._locate_leaf(img, best, prof)
            for cls in missing:
                u1, v1, u2, v2 = prof.regions[cls]
                sx, ox, sy, oy = leaf
                box = (sx * u1 + ox, sy * v1 + oy, sx * u2 + ox, sy * v2 + oy)
                box = (max(0.0, box[0]), max(0.0, box[1]), min(float(w), box[2]), min(float(h), box[3]))
                if box[2] - box[0] < 2 or box[3] - box[1] < 2:
                    continue  # region falls outside the image -> stays not_detected
                out[cls] = self._make(prepared, cls, box, "template_fallback", None, {
                    "profile_version": prof.version, "region_normalised": [u1, v1, u2, v2],
                    "leaf_anchor": anchor, "leaf_fit": [round(v, 3) for v in leaf],
                    "trust": "lower than detector: fixed layout region, no model evidence"})
        return out

    # ------------------------------------------------------------------ helpers
    def _locate_leaf(self, img: np.ndarray, best: dict[str, RawBox], profile: TemplateProfile | None = None) -> tuple[str, tuple[float, float, float, float]]:
        prof = profile or self.profile
        h, w = img.shape[:2]
        fit = fit_leaf_from_detections(best, prof.regions, prof.min_anchor_detections)
        if fit is not None:
            return "detections_fit", fit
        rect = page_rect_from_contour(img, prof.page_contour_min_area_frac)
        if rect is not None:
            x1, y1, x2, y2 = rect
            return "page_contour", (x2 - x1, x1, y2 - y1, y1)
        return "full_image", (float(w), 0.0, float(h), 0.0)

    def _make(self, prepared: PreparedImage, cls: str, box: Box, source: str, conf: float | None,
              extra: dict) -> FieldDetection:
        img = prepared.image
        h, w = img.shape[:2]
        cb = pad_and_clip(box, self.pad_px, w, h)
        crop = img[cb[1]:cb[3], cb[0]:cb[2]].copy()
        sha = crop_sha256(crop) if crop.size else ""
        return FieldDetection(
            field=cls, source=source, box=tuple(round(v, 2) for v in box), crop_box=cb,  # type: ignore[arg-type]
            box_in_original=tuple(round(v, 2) for v in apply_affine_to_box(box, prepared.inverse)),  # type: ignore[arg-type]
            confidence=conf, crop=crop, crop_sha256=sha,
            provenance={"source": source, "preprocessing": prepared.steps, "transform_original_to_prepared": prepared.matrix,
                        "crop_box_prepared": list(cb), "pad_px": self.pad_px, **extra},
        )


class UltralyticsBackend:
    """YOLOv8 backend loaded from a registry entry (sha256 verified before loading)."""

    def __init__(self, registry: ModelRegistry, entry: ModelEntry, device: str | None = None, imgsz: int | None = None) -> None:
        path = registry.verified_path(entry)  # raises ModelIntegrityError BEFORE anything is loaded
        from ultralytics import YOLO

        self.model = YOLO(str(path))
        names = [self.model.names[i] for i in sorted(self.model.names)]
        if tuple(names) != FIELD_CLASSES:
            raise ValueError(f"detector classes {names} != expected {list(FIELD_CLASSES)}")
        self.device = device
        self.imgsz = int(imgsz or entry.params.get("imgsz", 1024))  # type: ignore[arg-type]
        self.model_ref = {"model_id": entry.id, "version": entry.version, "sha256": entry.sha256}

    def predict(self, image_bgr: np.ndarray) -> list[RawBox]:
        res = self.model.predict(image_bgr, imgsz=self.imgsz, conf=0.05, verbose=False, device=self.device)[0]
        out: list[RawBox] = []
        for b in res.boxes:
            out.append(RawBox(cls=FIELD_CLASSES[int(b.cls[0].item())], conf=float(b.conf[0].item()),
                              xyxy=tuple(float(v) for v in b.xyxy[0].tolist())))  # type: ignore[arg-type]
        return out
