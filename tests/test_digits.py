"""Date digit CNN + date window/product scoring (fix sprint item 2)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import cv2
import numpy as np
import pytest

from cv_core.model_registry import ModelIntegrityError, ModelRegistry
from cv_core.readers.base import Candidate, Thresholds
from cv_core.readers.date import combine_box_digits, date_window, parse_date_text, read_date
from cv_core.readers.digits import DIGIT_TASK, DigitRecognizer, build_model, normalise_digit

REPO = Path(__file__).resolve().parents[1]


def _digit_cell(d: str, borders: bool = True) -> np.ndarray:
    cell = np.full((52, 46), 245, np.uint8)
    cv2.putText(cell, d, (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.3, 20, 3)
    if borders:
        cell[:2] = 40
        cell[:, -2:] = 40
    return cell


def test_normalise_digit_mnist_style() -> None:
    x = normalise_digit(_digit_cell("7"))
    assert x.shape == (28, 28) and x.dtype == np.float32
    assert x[0].max() == 0 and x[:, -1].max() == 0  # box-border remnants removed, background 0
    ys, xs = np.where(x > 0.3)
    assert 4 <= ys.min() and ys.max() <= 23 and 4 <= xs.min() <= 14  # ink centred in the 20x20 core
    assert normalise_digit(np.full((40, 40), 250, np.uint8)).max() == 0  # blank cell -> empty


def test_window_and_product_scoring() -> None:
    w = date_window(dt.date(2026, 11, 25), 6, 6)
    assert w == (dt.date(2026, 5, 25), dt.date(2027, 5, 25))
    assert parse_date_text("25112026", window=w)[0] == "2026-11-25"
    iso, err, _ = parse_date_text("25112024", window=w)
    assert iso is None and "outside plausible window" in err  # type: ignore[operator]
    # day options: '2' (0.9) and '7' (0.1); year '2026' vs '2025'(window excludes 2025-11)
    opts = [[("2", 0.9), ("7", 0.1)], [("5", 0.99)], [("1", 0.99)], [("1", 0.99)], [("2", 0.99)], [("0", 0.99)],
            [("2", 0.99)], [("6", 0.6), ("5", 0.4)]]
    c = combine_box_digits(opts, 2000, 2099, scoring="product", window=w, source="digit_cnn")
    assert c[0].parsed == "2026-11-25" and c[0].meta["source"] == "digit_cnn"
    expected = 0.9 * 0.99 ** 6 * 0.6
    assert c[0].score == pytest.approx(expected)
    assert all(x.parsed != "2025-11-25" for x in c)  # 2025-11-25 is outside the window


def test_read_date_prefers_cnn_boxes_and_falls_back() -> None:
    th = Thresholds(version="t", calibration="synthetic_only", thresholds={"date": 0.5})
    w = date_window(dt.date(2026, 11, 25))
    box = [Candidate(text="25112026", score=0.8, parsed="2026-11-25", meta={"source": "digit_cnn"})]
    line = [Candidate(text="26/11/2026", score=0.95)]
    r = read_date(box, line, th, window=w, prefer_boxes=True)
    assert r.value_normalised == "2026-11-25" and r.state == "confident"
    assert any("disagrees" in x for x in r.reasons)
    r2 = read_date(None, line, th, window=w, prefer_boxes=True)  # no valid box candidate -> TrOCR fallback
    assert r2.value_normalised == "2026-11-26"


def test_registry_sha_verification(tmp_path: Path) -> None:
    import torch

    p = tmp_path / "models" / "digits" / "r" / "best.pt"
    p.parent.mkdir(parents=True)
    torch.save({"model_state_dict": build_model().state_dict()}, p)
    reg = ModelRegistry(tmp_path / "models" / "registry.json")
    e = reg.register(task=DIGIT_TASK, version="r", file_path=p)
    reg.set_status(e.id, "active")
    assert DigitRecognizer.from_registry(reg).probabilities([_digit_cell("3")]).shape == (1, 10)
    p.write_bytes(p.read_bytes() + b"x")
    with pytest.raises(ModelIntegrityError):
        DigitRecognizer.from_registry(reg)


@pytest.mark.skipif(ModelRegistry(REPO / "models" / "registry.json").get_active(DIGIT_TASK) is None, reason="no trained digit CNN")
def test_active_model_reads_train_font_digits() -> None:
    from PIL import Image

    from synth.fonts import available_handwriting
    from synth.handwriting import HandParams, draw_hand_text

    fonts = available_handwriting(["Kalam"], REPO / "data" / "fonts")
    if not fonts:
        pytest.skip("fonts missing")
    rec = DigitRecognizer.from_registry(REPO / "models" / "registry.json")
    cells = []
    for d in "0123456789":
        img = Image.new("RGB", (46, 52), (245, 245, 240))
        draw_hand_text(img, d, 12, 42, HandParams(font_path=fonts["Kalam"], size_px=36, color_rgb=(20, 40, 140),
                                                  size_jitter=0, wobble_px=0), np.random.default_rng(0))
        cells.append(cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR))
    got = [o[0][0] for o in rec.options(cells)]
    assert sum(g == d for g, d in zip(got, "0123456789")) >= 9, got
