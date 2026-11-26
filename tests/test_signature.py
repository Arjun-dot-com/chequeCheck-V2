"""Phase 5: signature data loaders, split, thresholds, SG-01 outcomes, readiness gating."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import cv2
import numpy as np
import pytest

from core.components import ComponentStatus, load_signature_component
from core.signature_check import signature_evidence
from cv_core.signature.data import load_any, load_bhsig, load_cedar, make_pairs, writer_split
from cv_core.signature.preprocess import normalise_signature
from cv_core.signature.verifier import SignatureThresholds
from validation.engine import RulesEngine
from validation.rules_base import BankAnswer, FieldView

REPO = Path(__file__).resolve().parents[1]


def _sig_img(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    img = np.full((80, 220), 255, np.uint8)
    pts = np.cumsum(rng.integers(-6, 7, (30, 2)), axis=0) + [40, 110]
    cv2.polylines(img, [pts[:, ::-1].astype(np.int32)], False, 0, 2)
    return img


def _write(p: Path, seed: int) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(p), _sig_img(seed))


def test_loaders_both_layouts(tmp_path: Path) -> None:
    for w in (1, 2, 3):
        for n in (1, 2, 3):
            _write(tmp_path / "cedar" / "full_org" / f"original_{w}_{n}.png", w * 10 + n)
            _write(tmp_path / "cedar" / "full_forg" / f"forgeries_{w}_{n}.png", 100 + w * 10 + n)
    for w in (101, 102):
        for n in (1, 2):
            _write(tmp_path / "bh" / "Hindi" / str(w) / f"H-S-{w}-G-{n:02d}.tif", w + n)
            _write(tmp_path / "bh" / "Hindi" / str(w) / f"H-S-{w}-F-{n:02d}.tif", 500 + w + n)
    ced = load_cedar(tmp_path / "cedar")
    bh = load_bhsig(tmp_path / "bh")
    assert len(ced) == 18 and sum(s.genuine for s in ced) == 9 and {s.writer for s in ced} == {"cedar:1", "cedar:2", "cedar:3"}
    assert len(bh) == 8 and {s.writer for s in bh} == {"bhsig-H:101", "bhsig-H:102"}
    allx = load_any([tmp_path / "cedar", tmp_path / "bh", tmp_path / "missing"])
    assert len(allx) == 26


def test_writer_independent_split_and_pairs(tmp_path: Path) -> None:
    for w in range(1, 21):
        for n in (1, 2, 3, 4):
            _write(tmp_path / "full_org" / f"original_{w}_{n}.png", w * 7 + n)
            _write(tmp_path / "full_forg" / f"forgeries_{w}_{n}.png", 1000 + w * 7 + n)
    s = load_cedar(tmp_path)
    sp = writer_split(s, seed=1)
    assert not (set(sp["train"]) & set(sp["test"])) and not (set(sp["val"]) & set(sp["test"])) and not (set(sp["train"]) & set(sp["val"]))
    assert sum(len(v) for v in sp.values()) == 20
    pairs = make_pairs(s, sp["test"], np.random.default_rng(0))
    writer_of = {x.path: x.writer for x in s}
    assert all(writer_of[a] in sp["test"] and writer_of[b] in sp["test"] for a, b, _, _ in pairs)
    labels = [p[2] for p in pairs]
    assert labels.count(0) == labels.count(1)  # balanced
    for a, b, lab, kind in pairs:
        if kind == "genuine":
            assert lab == 0 and writer_of[a] == writer_of[b]
        elif kind == "other_writer":
            assert lab == 1 and writer_of[a] != writer_of[b]
        else:
            assert lab == 1 and kind == "skilled_forgery" and writer_of[a] == writer_of[b]


def test_preprocess() -> None:
    x = normalise_signature(_sig_img(3))
    assert x.shape == (105, 105) and x.dtype == np.float32 and 0 <= x.min() and x.max() <= 1
    assert x[0, 0] == 0.0 and x.max() > 0.5  # background 0, ink high


def test_eer_and_threshold_selection() -> None:
    from train_signature import choose_thresholds, eer, far_frr

    d = np.array([0.1, 0.2, 0.3, 0.35, 0.6, 0.7, 0.8, 0.9])
    y = np.array([0, 0, 0, 1, 0, 1, 1, 1])
    e, t = eer(d, y)
    assert 0 <= e <= 0.5
    far, frr = far_frr(d, y, 0.3)
    assert far == 0.0 and frr == 0.25
    t_low, t_high, _ = choose_thresholds(d, y, 0.0, 0.0)
    assert t_low <= t_high and far_frr(d, y, t_low)[0] == 0.0 and far_frr(d, y, t_high)[1] == 0.0
    sep = np.array([0.1, 0.2, 0.8, 0.9])
    lo, hi, note = choose_thresholds(sep, np.array([0, 0, 1, 1]), 0.0, 0.0)
    assert lo <= hi


# ---------------------------------------------------------------- SG-01 integration (fake verifier/bank)

TH = SignatureThresholds(t_low=0.3, t_high=0.6, calibration="calibrated (public dataset)")


class FakeVerifier:
    model_ref = {"model_id": "fake"}
    thresholds = TH

    def __init__(self, d: dict[str, float]) -> None:
        self.d = d
        self.calls = 0

    def distances(self, query: np.ndarray, refs: list[np.ndarray]) -> list[float]:
        self.calls += 1
        return [self.d[str(int(r[0, 0]))] for r in refs]  # reference images encode their signatory in pixel (0,0)


class FakeBank:
    def __init__(self, sigs: list[dict], required: int = 1) -> None:
        self.sigs, self.required = sigs, required

    def account(self, no: str) -> BankAnswer:
        return BankAnswer(available=True, found=True, data={"status": "active", "required_signatories": self.required})

    def signatures(self, no: str) -> BankAnswer:
        return BankAnswer(available=True, found=True, data={"items": self.sigs})

    def signature_image(self, sig_id: int) -> bytes:
        img = np.full((20, 40), 255, np.uint8)
        img[0, 0] = int(sig_id)  # tag
        return cv2.imencode(".png", img)[1].tobytes()


def _sg01(evidence: dict):  # noqa: ANN202
    eng = RulesEngine()
    flds = {"signature": FieldView(state="unsupported", source="detector")}
    ctx = eng.context("paying", flds, dt.date(2026, 11, 25), signature=evidence)
    return next(r for r in eng.rules if r.id == "SG-01").run(ctx)


CROP = np.zeros((40, 100, 3), np.uint8)


@pytest.mark.parametrize("dist,expected", [(0.1, "pass"), (0.9, "fail_verified"), (0.45, "fail_unverified")])
def test_sg01_bands(dist: float, expected: str) -> None:
    ev = signature_evidence(FakeVerifier({"1": dist, "2": dist + 0.05}), CROP, "123456789012",
                            FakeBank([{"id": 1, "signatory_id": "s1"}, {"id": 2, "signatory_id": "s1"}]), "detector")
    assert ev["per_signatory"]["s1"]["min_distance"] == pytest.approx(dist)  # best (min) over references
    assert _sg01(ev).outcome == expected


def test_sg01_missing_reference_and_unavailable() -> None:
    ev = signature_evidence(FakeVerifier({}), CROP, "123456789012", FakeBank([]), "detector")
    r = _sg01(ev)
    assert r.outcome == "not_checked" and r.reason.startswith("missing_reference")
    r2 = _sg01(signature_evidence(None, CROP, "1", FakeBank([]), "detector"))
    assert r2.outcome == "not_checked" and "component_unavailable" in r2.reason
    # bank-down reasons already carry the prefix: it must not be repeated
    r3 = _sg01({"status": "component_unavailable", "reason": "component_unavailable: mock bank (ConnectTimeout)"})
    assert r3.reason == "component_unavailable: mock bank (ConnectTimeout)" and r3.reason.count("component_unavailable") == 1
    assert _sg01(None).outcome == "not_checked"


def test_sg01_multi_signatory_and_template_crop() -> None:
    sigs = [{"id": 1, "signatory_id": "s1"}, {"id": 2, "signatory_id": "s2"}]
    any_one = signature_evidence(FakeVerifier({"1": 0.1, "2": 0.9}), CROP, "1", FakeBank(sigs, required=1), "detector")
    assert _sg01(any_one).outcome == "pass"
    jointly = signature_evidence(FakeVerifier({"1": 0.1, "2": 0.9}), CROP, "1", FakeBank(sigs, required=2), "detector")
    assert _sg01(jointly).outcome == "fail_verified"  # every required signatory must pass
    tmpl = signature_evidence(FakeVerifier({"1": 0.1}), CROP, "1", FakeBank(sigs[:1]), "template_fallback")
    assert _sg01(tmpl).outcome == "fail_unverified"  # no detector evidence -> never a verified result


# ---------------------------------------------------------------- readiness gating


def _registry_with_checkpoint(tmp_path: Path):  # noqa: ANN202
    import torch

    from cv_core.model_registry import ModelRegistry
    from cv_core.snn_model import SiameseNetwork

    ck = tmp_path / "models" / "signature" / "r1" / "best.pt"
    ck.parent.mkdir(parents=True)
    torch.save({"model_state_dict": SiameseNetwork().state_dict()}, ck)
    reg = ModelRegistry(tmp_path / "models" / "registry.json")
    e = reg.register(task="signature_verifier", version="r1", file_path=ck)
    reg.set_status(e.id, "active")
    th = tmp_path / "th.yaml"
    th.write_text("version: t\nthresholds: {}\nsignature: {t_low: 0.3, t_high: 0.6, calibration: 'calibrated (public dataset)'}\n",
                  encoding="utf-8")
    return reg, ck, th


def test_signature_ready_only_with_verified_checkpoint(tmp_path: Path) -> None:
    reg, ck, th = _registry_with_checkpoint(tmp_path)
    st: dict[str, ComponentStatus] = {}
    v = load_signature_component(reg.path, st, th)
    assert v is not None and st["signature"].ready and "sha256 verified" in st["signature"].detail
    d = v.distances(_sig_img(1), [_sig_img(1), _sig_img(2)])  # type: ignore[attr-defined]
    assert d[0] == pytest.approx(0.0, abs=1e-4) and d[1] >= 0
    # tampered checkpoint -> not ready
    ck.write_bytes(ck.read_bytes() + b"x")
    st2: dict[str, ComponentStatus] = {}
    assert load_signature_component(reg.path, st2, th) is None and not st2["signature"].ready
    assert "sha256" in st2["signature"].detail


def test_signature_not_ready_without_thresholds_or_model(tmp_path: Path) -> None:
    reg, ck, th = _registry_with_checkpoint(tmp_path)
    th.write_text("version: t\nthresholds: {}\n", encoding="utf-8")
    st: dict[str, ComponentStatus] = {}
    assert load_signature_component(reg.path, st, th) is None and not st["signature"].ready
    st2: dict[str, ComponentStatus] = {}
    assert load_signature_component(tmp_path / "nope" / "registry.json", st2, th) is None and not st2["signature"].ready
