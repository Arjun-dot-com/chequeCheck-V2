"""Extraction stage + legacy /scan adapter wiring with fake models (no weights needed)."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from cv_core.extraction import ChequeExtractor
from cv_core.field_detector import FieldDetector, RawBox, TemplateProfile
from cv_core.readers.base import Candidate, Thresholds

REPO = Path(__file__).resolve().parents[1]
PROFILE = TemplateProfile.load()


class FakeEngine:
    """Returns the same candidates for every crop (per-call override via ``by_call``)."""

    def __init__(self, ref: str, cands: list[Candidate]) -> None:
        self.model_ref = ref
        self.cands = cands
        self.calls: list[int] = []

    def recognize_batch(self, crops: list[np.ndarray]) -> list[list[Candidate]]:
        self.calls.append(len(crops))
        return [[c.model_copy(deep=True) for c in self.cands] for _ in crops]


class FakeBackend:
    model_ref = {"model_id": "fake-det", "version": "0", "sha256": "0" * 64}

    def __init__(self, boxes: list[RawBox]) -> None:
        self.boxes = boxes

    def predict(self, img: np.ndarray) -> list[RawBox]:
        return self.boxes


class FakeMicr:
    def read(self, crop, thresholds, provenance=None):  # noqa: ANN001, ANN201
        from cv_core.readers.base import ReadResult

        return ReadResult(field="micr_line", state="uncertain", provenance=list(provenance or []),
                          reasons=["optical read; magnetic ink is NOT verified"])


def _leaf(cls: str, w: int = 1600, h: int = 729) -> tuple[float, float, float, float]:
    u1, v1, u2, v2 = PROFILE.regions[cls]
    return (u1 * w, v1 * h, u2 * w, v2 * h)


@pytest.fixture()
def extractor(tmp_path: Path) -> ChequeExtractor:
    th = tmp_path / "th.yaml"
    th.write_text("version: t\ncalibration: synthetic_only\nthresholds:\n  payee: 0.5\n  amount_figures: 0.5\n"
                  "  amount_words: 0.5\n  date: 0.5\n  ifsc: 0.5\n  account_number: 0.5\n  bank_block: 0.5\n  micr_line: 0.5\n",
                  encoding="utf-8")
    boxes = [RawBox(cls=c, conf=0.9, xyxy=_leaf(c)) for c in ("payee", "amount_figures", "date", "micr_line")]
    det = FieldDetector(FakeBackend(boxes), PROFILE)
    hw = FakeEngine("fake-htr", [Candidate(text="1,25,000/-", score=0.9, meta={"n_tokens": 5})])
    pr = FakeEngine("fake-printed", [Candidate(text="XKLB0123456", score=0.95, meta={"n_tokens": 5})])
    ex = ChequeExtractor(thresholds=th, detector=det, htr=hw, printed=pr, micr=FakeMicr(), store_dir=tmp_path / "store")  # type: ignore[arg-type]
    ex.cfg["preprocess"] = {"deskew": False}
    return ex


def _image() -> np.ndarray:
    rng = np.random.default_rng(0)
    img = np.full((729, 1600, 3), 245, np.uint8)
    img[..., 1] = rng.integers(200, 255, (729, 1600)).astype(np.uint8)
    return img


def test_extraction_states_fallback_cap_and_provenance(extractor: ChequeExtractor) -> None:
    res = extractor.extract(_image())
    f = res.fields
    assert set(f) >= {"payee", "amount_words", "amount_figures", "date", "ifsc", "account_number", "bank_block", "micr_line", "signature"}
    # detector-sourced figures: parses, above threshold -> confident
    assert f["amount_figures"].value_normalised == 12_500_000 and f["amount_figures"].state == "confident"
    # ifsc came from TEMPLATE FALLBACK -> value read, but capped at uncertain
    assert f["ifsc"].value_normalised == "XKLB0123456" and f["ifsc"].state == "uncertain"
    assert any("TEMPLATE FALLBACK" in r for r in f["ifsc"].reasons)
    # amount_words: fake reads figures text -> does not parse -> uncertain, no value
    assert f["amount_words"].value_normalised is None and f["amount_words"].state == "uncertain"
    det_step = next(s for s in f["amount_figures"].provenance if s["step"] == "detect")
    assert det_step["input_image_sha256"] == res.input_sha256 and len(det_step["crop_sha256"]) == 64
    assert Path(det_step["crop_path"]).is_file()
    assert "transform_original_to_prepared" in det_step
    assert f["signature"].state in ("unsupported", "not_detected")
    assert res.timings_ms["total"] > 0 and res.versions["thresholds"] == "t"
    assert len(extractor.htr.calls) == 1 and len(extractor.printed.calls) == 1  # one batched GPU call each


def test_missing_fields_not_detected(extractor: ChequeExtractor) -> None:
    extractor.detector.template_fallback = False
    res = extractor.extract(_image())
    assert res.fields["ifsc"].state == "not_detected" and res.fields["bank_block"].state == "not_detected"


def test_legacy_adapter_no_fake_confidence_or_default_false(extractor: ChequeExtractor, tmp_path: Path) -> None:
    from cv_core.pipeline import ChequeProcessingPipeline

    p = ChequeProcessingPipeline(extractor=extractor)
    img_path = tmp_path / "c.png"
    cv2.imwrite(str(img_path), _image())
    out = p.process_cheque(str(img_path))
    data = out["extracted_data"]
    assert data["amount"]["confidence"] == pytest.approx(90.0) and data["amount"]["amount_paise"] == 12_500_000
    assert data["amount"]["state"] == "confident"
    for item in data.values():
        assert item["confidence"] is None or 0 <= item["confidence"] <= 100
        assert "state" in item
    v = out["validation"]
    assert v["is_signed"] is None and v["amount_tamper_flag"] is None and v["payee_tamper_flag"] is None
    assert {c["name"]: c["outcome"] for c in v["checks"]} == {
        "signature_match": "not_checked", "amount_visual_match": "not_applicable", "payee_match": "not_checked"}
    assert "magnetic" in data["micr_code"]["note"]


def test_no_hardcoded_confidence_in_code() -> None:
    offenders = []
    for py in list((REPO / "cv_core").rglob("*.py")) + [REPO / "app.py"]:
        for i, line in enumerate(py.read_text(encoding="utf-8").splitlines(), 1):
            if "100.0" in line and not line.strip().startswith("#"):
                offenders.append(f"{py.name}:{i}")
    assert offenders == []


def test_thresholds_file_is_loadable() -> None:
    th = Thresholds.load(REPO / "config" / "thresholds.yaml")
    assert th.calibration in ("none", "synthetic_only")
