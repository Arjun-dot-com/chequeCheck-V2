"""FieldDetector tests with a fake backend: box/crop math, transforms, best-box choice, template fallback."""

from __future__ import annotations

import hashlib

import cv2
import numpy as np
import pytest

from cv_core.field_detector import (
    FIELD_CLASSES,
    FieldDetector,
    RawBox,
    TemplateProfile,
    best_per_class,
    fit_leaf_from_detections,
)
from cv_core.geometry import (
    apply_affine_to_box,
    estimate_skew_deg,
    identity_matrix,
    pad_and_clip,
    prepare_image,
)

PROFILE = TemplateProfile.load()


class FakeBackend:
    model_ref = {"model_id": "fake", "version": "0", "sha256": "0" * 64}

    def __init__(self, boxes: list[RawBox]) -> None:
        self.boxes = boxes
        self.seen_shapes: list[tuple[int, ...]] = []

    def predict(self, image_bgr: np.ndarray) -> list[RawBox]:
        self.seen_shapes.append(image_bgr.shape)
        return self.boxes


def _canvas(w: int = 1600, h: int = 729, value: int = 255) -> np.ndarray:
    rng = np.random.default_rng(0)
    img = np.full((h, w, 3), value, np.uint8)
    img[:, :, 0] = np.clip(img[:, :, 0].astype(int) - rng.integers(0, 30, (h, w)), 0, 255)  # texture -> unique crops
    return img


def _leaf_box(cls: str, sx: float, ox: float, sy: float, oy: float) -> tuple[float, float, float, float]:
    u1, v1, u2, v2 = PROFILE.regions[cls]
    return (sx * u1 + ox, sy * v1 + oy, sx * u2 + ox, sy * v2 + oy)


# ---------------------------------------------------------------- geometry


def test_pad_and_clip() -> None:
    assert pad_and_clip((10.2, 20.7, 50.1, 60.0), 6, 1000, 1000) == (4, 14, 57, 66)
    assert pad_and_clip((1, 2, 995, 999.5), 8, 1000, 1000) == (0, 0, 1000, 1000)  # clipped at edges
    assert pad_and_clip((990, 990, 1200, 1200), 4, 1000, 1000) == (986, 986, 1000, 1000)


def test_affine_box_mapping() -> None:
    assert apply_affine_to_box((1, 2, 3, 4), identity_matrix()) == (1, 2, 3, 4)
    m = [[0.5, 0, 10], [0, 0.5, 20]]
    assert apply_affine_to_box((100, 100, 200, 300), m) == (60, 70, 110, 170)


def test_prepare_resize_transform_and_inverse() -> None:
    img = _canvas(3200, 1458)
    p = prepare_image(img, deskew=False, max_side=1600)
    assert p.image.shape[1] == 1600 and p.original_size == (3200, 1458)
    assert p.steps[0]["step"] == "resize"
    back = apply_affine_to_box((100, 50, 300, 150), p.inverse)
    assert back == pytest.approx((200, 100, 600, 300), abs=1e-6)


def test_deskew_levels_lines_and_records_transform() -> None:
    img = np.full((800, 1600, 3), 255, np.uint8)
    for y in range(150, 700, 90):
        cv2.line(img, (100, y), (1500, y), (0, 0, 0), 3)
    rot = cv2.getRotationMatrix2D((800, 400), -3.0, 1.0)  # tilt content by +3 deg (y-down atan2)
    tilted = cv2.warpAffine(img, rot, (1600, 800), borderValue=(255, 255, 255))
    gray = cv2.cvtColor(tilted, cv2.COLOR_BGR2GRAY)
    assert estimate_skew_deg(gray) == pytest.approx(3.0, abs=0.4)
    p = prepare_image(tilted)
    assert p.steps[-1]["params"]["applied"] is True
    after = estimate_skew_deg(cv2.cvtColor(p.image, cv2.COLOR_BGR2GRAY))
    assert abs(after) < 0.5
    # a point maps prepared -> original -> prepared consistently
    box = (700.0, 380.0, 900.0, 420.0)
    orig = apply_affine_to_box(box, p.inverse)
    again = apply_affine_to_box(orig, p.matrix)
    assert again[0] <= box[0] + 1 and again[2] >= box[2] - 1  # AABB of rotated box contains the original


def test_flat_image_not_deskewed() -> None:
    p = prepare_image(_canvas())
    assert p.matrix == identity_matrix()
    assert p.steps[-1]["params"]["applied"] is False


# ---------------------------------------------------------------- detection


def test_best_box_is_highest_confidence_not_last() -> None:
    boxes = [RawBox(cls="payee", conf=0.9, xyxy=(0, 0, 10, 10)), RawBox(cls="payee", conf=0.4, xyxy=(5, 5, 20, 20)),
             RawBox(cls="date", conf=0.1, xyxy=(0, 0, 5, 5)), RawBox(cls="ifsc", conf=0.8, xyxy=(10, 10, 10, 20))]
    best = best_per_class(boxes, 0.25)
    assert best["payee"].conf == 0.9
    assert "date" not in best  # below threshold
    assert "ifsc" not in best  # degenerate box


def test_detector_crops_padding_sha_and_provenance() -> None:
    img = _canvas()
    box = (100.4, 200.6, 400.2, 260.1)
    det = FieldDetector(FakeBackend([RawBox(cls="payee", conf=0.88, xyxy=box)]), PROFILE, pad_px=6,
                        template_fallback=False)
    p = prepare_image(img, deskew=False)
    out = det.detect(p)
    assert set(out) == {"payee"}
    d = out["payee"]
    assert d.source == "detector" and d.confidence == pytest.approx(0.88)
    assert d.crop_box == (94, 194, 407, 267)
    assert d.crop.shape == (267 - 194, 407 - 94, 3)
    np.testing.assert_array_equal(d.crop, img[194:267, 94:407])
    ok, png = cv2.imencode(".png", d.crop)
    assert d.crop_sha256 == hashlib.sha256(png.tobytes()).hexdigest()
    assert d.box_in_original == pytest.approx(box, abs=0.01)
    assert d.provenance["detector"]["model_id"] == "fake" and d.provenance["pad_px"] == 6
    assert "transform_original_to_prepared" in d.provenance


def test_detection_runs_on_the_prepared_geometry() -> None:
    img = _canvas(3200, 1458)
    backend = FakeBackend([RawBox(cls="date", conf=0.9, xyxy=(1200, 50, 1500, 120))])
    det = FieldDetector(backend, PROFILE, template_fallback=False)
    p = prepare_image(img, deskew=False, max_side=1600)
    d = det.detect(p)["date"]
    assert backend.seen_shapes == [p.image.shape]  # detector saw the SAME image we crop from
    assert d.box_in_original == pytest.approx((2400, 100, 3000, 240), abs=0.01)


def test_template_fallback_anchored_on_detections() -> None:
    sx, ox, sy, oy = 1400.0, 120.0, 640.0, 60.0  # leaf placed inside a bigger image
    img = _canvas(1700, 800)
    anchors = ["payee", "date", "micr_line"]
    boxes = [RawBox(cls=c, conf=0.9, xyxy=_leaf_box(c, sx, ox, sy, oy)) for c in anchors]
    out = FieldDetector(FakeBackend(boxes), PROFILE).detect(prepare_image(img, deskew=False))
    assert set(out) == set(FIELD_CLASSES)
    fit = fit_leaf_from_detections({b.cls: b for b in boxes}, PROFILE.regions, 2)
    assert fit == pytest.approx((sx, ox, sy, oy), rel=1e-6)
    for c in FIELD_CLASSES:
        d = out[c]
        if c in anchors:
            assert d.source == "detector"
            continue
        assert d.source == "template_fallback" and d.confidence is None
        assert d.provenance["leaf_anchor"] == "detections_fit"
        assert d.provenance["profile_version"] == PROFILE.version
        assert d.box == pytest.approx(_leaf_box(c, sx, ox, sy, oy), abs=0.02)
        assert d.crop.size > 0


def test_template_fallback_full_image_and_page_contour() -> None:
    flat = _canvas(1600, 729)
    out = FieldDetector(FakeBackend([]), PROFILE).detect(prepare_image(flat, deskew=False))
    assert all(d.source == "template_fallback" for d in out.values()) and len(out) == 9
    assert out["amount_figures"].provenance["leaf_anchor"] == "full_image"
    assert out["amount_figures"].box == pytest.approx(_leaf_box("amount_figures", 1600, 0, 729, 0), abs=0.02)

    photo = np.full((1000, 2000, 3), 40, np.uint8)  # dark desk
    photo[150:850, 200:1800] = 245  # bright leaf 1600 x 700 at (200, 150)
    out2 = FieldDetector(FakeBackend([]), PROFILE).detect(prepare_image(photo, deskew=False))
    d = out2["signature"]
    assert d.provenance["leaf_anchor"] == "page_contour"
    assert d.box == pytest.approx(_leaf_box("signature", 1600, 200, 700, 150), abs=2.0)


def test_missing_after_fallback_and_disabled_fallback() -> None:
    img = _canvas()
    out = FieldDetector(FakeBackend([]), PROFILE, template_fallback=False).detect(prepare_image(img, deskew=False))
    assert out == {}  # callers mark these not_detected
    # anchors that push a region completely off-image -> that class stays missing
    boxes = [RawBox(cls="bank_block", conf=0.9, xyxy=_leaf_box("bank_block", 1600, -1500, 729, 0)),
             RawBox(cls="ifsc", conf=0.9, xyxy=_leaf_box("ifsc", 1600, -1500, 729, 0))]
    boxes = [RawBox(cls=b.cls, conf=b.conf, xyxy=(max(0, b.xyxy[0]), b.xyxy[1], max(1, b.xyxy[2]), b.xyxy[3])) for b in boxes]
    out2 = FieldDetector(FakeBackend(boxes), PROFILE).detect(prepare_image(img, deskew=False))
    assert "amount_figures" not in out2  # region far right of a leaf shifted left off-image


def test_config_validation(tmp_path) -> None:  # noqa: ANN001
    with pytest.raises(ValueError):
        FieldDetector(FakeBackend([]), PROFILE, pad_px=12)
    bad = tmp_path / "p.yaml"
    bad.write_text("regions: {}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        TemplateProfile.load(bad)
    assert set(PROFILE.regions) == set(FIELD_CLASSES)
