"""Phase 3: cheque format identification, unknown-format handling, FM-01, manual override, both formats."""

from __future__ import annotations

import csv
import datetime as dt
import json
import time
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from cv_core.formats.identify import FormatIdentifier, FormatIndex, FormatResult, fingerprint, manual, unavailable
from cv_core.formats.profiles import DETECTOR_ONLY, profile_for
from validation.engine import RulesEngine
from validation.rules_base import FieldView

REPO = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ toy layouts (no dataset needed)
def _leaf(kind: str, seed: int) -> np.ndarray:
    """A 2000x900 'leaf' whose printed header differs by kind; handwriting-like noise elsewhere varies by seed."""
    rng = np.random.default_rng(seed)
    img = np.full((900, 2000, 3), 245, np.uint8)
    if kind == "A":
        cv2.circle(img, (110, 80), 55, (40, 40, 160), -1)
        cv2.putText(img, "ALPHA BANK", (190, 100), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (40, 40, 160), 5)
    elif kind == "B":
        cv2.rectangle(img, (40, 30), (500, 150), (30, 120, 30), -1)
        cv2.putText(img, "beta", (600, 120), cv2.FONT_HERSHEY_SIMPLEX, 3.0, (30, 120, 30), 8)
    else:  # a layout nobody registered
        for x in range(40, 1350, 90):
            cv2.line(img, (x, 20), (x + 60, 170), (90, 90, 90), 6)
    for _ in range(25):
        x, y = int(rng.integers(100, 1800)), int(rng.integers(250, 850))
        cv2.putText(img, "abc", (x, y), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 1.5, (150, 60, 20), 2)
    return img


def _toy_identifier() -> FormatIdentifier:
    refs = [("cts2010_synthetic/alpha", _leaf("A", 1)), ("cts2010_synthetic/alpha", _leaf("A", 2)),
            ("idrbt/beta", _leaf("B", 3)), ("idrbt/beta", _leaf("B", 4))]
    vecs = np.stack([fingerprint(img)[0] for _, img in refs])
    return FormatIdentifier(FormatIndex(version="toy", layouts=[lay for lay, _ in refs], vectors=vecs, min_similarity=0.6, min_margin=0.125))


def test_identifies_known_layouts_and_refuses_unknown() -> None:
    ident = _toy_identifier()
    a, b, c = ident.identify(_leaf("A", 11)), ident.identify(_leaf("B", 12)), ident.identify(_leaf("C", 13))
    assert (a.format, a.status, a.layout) == ("cts2010_synthetic", "identified", "cts2010_synthetic/alpha")
    assert (b.format, b.status) == ("idrbt", "identified")
    assert c.format == "unknown" and c.status == "unknown" and c.reasons  # never silently cts2010
    for r in (a, b, c):  # measurements, not invented probabilities
        assert r.similarity is not None and r.margin is not None and r.thresholds == {"min_similarity": 0.6, "min_margin": 0.125}
        assert r.index_version == "toy" and r.selection == "automatic"


def test_index_roundtrip_and_definition_guard(tmp_path: Path) -> None:
    ident = _toy_identifier()
    p = tmp_path / "idx.npz"
    sha = ident.index.save(p)
    back = FormatIndex.load(p)
    assert back.sha256 == sha and back.layouts == ident.index.layouts and np.allclose(back.vectors, ident.index.vectors)


def test_manual_keeps_automatic_evidence_and_validates() -> None:
    auto = FormatResult(format="unknown", status="unknown", layout="idrbt/axis", similarity=0.4, margin=0.0)
    m = manual("idrbt", auto)
    assert m.status == "manual" and m.selection == "manual" and m.automatic_prediction["status"] == "unknown"
    with pytest.raises(ValueError):
        manual("cts2099", auto)
    assert unavailable("no index").status == "unavailable"


def test_profiles_per_format() -> None:
    assert profile_for("cts2010_synthetic") is None  # original detector default (path unchanged)
    idr = profile_for("idrbt")
    assert set(idr.regions) == {"payee", "amount_words", "amount_figures", "date", "micr_line"}  # no bank-specific fallback
    assert profile_for("unknown") is DETECTOR_ONLY and DETECTOR_ONLY.regions == {}


# ------------------------------------------------------------------ FM-01
def _fm01(fmt: dict | None) -> object:
    eng = RulesEngine()
    rule = next(r for r in eng.rules if r.id == "FM-01")
    return rule.run(eng.context("presenting", {"date": FieldView(state="not_detected")}, dt.date(2026, 1, 1), cheque_format=fmt))


def test_fm01_outcomes() -> None:
    ident = {"status": "identified", "format": "idrbt", "layout": "idrbt/axis", "similarity": 0.8, "margin": 0.4}
    assert _fm01(ident).outcome == "pass"
    assert _fm01({"status": "unknown", "format": "unknown", "reasons": ["no layout"]}).outcome == "fail_unverified"
    assert _fm01({"status": "unavailable", "format": "unknown", "reasons": ["format identifier not loaded"]}).outcome == "not_checked"
    assert _fm01(None).outcome == "not_checked"
    agree = {"status": "manual", "format": "idrbt", "automatic_prediction": {"status": "unknown", "format": "unknown"}}
    assert _fm01(agree).outcome == "pass"
    contra = {"status": "manual", "format": "idrbt", "automatic_prediction": {"status": "identified", "format": "cts2010_synthetic", "layout": "x"}}
    r = _fm01(contra)
    assert r.outcome == "fail_unverified" and "contradicts" in r.reason
    assert r.requirement == "required" and not r.hard  # Phase 7: FM-01 required (rules-1.4.0)


# ------------------------------------------------------------------ real images of both formats (skipped without data)
def _real_identifier() -> FormatIdentifier:
    try:
        return FormatIdentifier.from_registry(REPO / "models" / "registry.json")
    except FileNotFoundError as exc:
        pytest.skip(f"format index not built: {exc}")


def _held_out_idrbt(n: int) -> list[Path]:
    lab = REPO / "datasets" / "idrbt" / "annotations" / "labels.csv"
    if not lab.is_file():
        pytest.skip("IDRBT dataset not present")
    refs = {Path(r["source"]).name for r in _real_identifier().index.references}
    files = [REPO / "datasets" / "idrbt" / "images" / r["image_file"] for r in csv.DictReader(open(lab, encoding="utf-8"))]
    return [f for f in files if f.name not in refs and f.is_file()][-n:]


def test_real_idrbt_never_identified_as_cts2010() -> None:
    ident = _real_identifier()
    for p in _held_out_idrbt(6):
        r = ident.identify(cv2.imread(str(p)))
        assert r.format in ("idrbt", "unknown"), (p.name, r.format, r.similarity)


def test_real_synthetic_never_identified_as_idrbt() -> None:
    ident = _real_identifier()
    files = sorted((REPO / "data" / "synth" / "v1" / "test" / "images").glob("*.jpg"))[-6:]
    if not files:
        pytest.skip("synthetic test split not present")
    for p in files:
        r = ident.identify(cv2.imread(str(p)))
        assert r.format in ("cts2010_synthetic", "unknown"), (p.name, r.format)


# ------------------------------------------------------------------ end to end through the API (fake extractor)
class _FixedIdentifier:
    def __init__(self, fmt: str, status: str) -> None:
        self.fmt, self.status = fmt, status

    def identify(self, img: np.ndarray) -> FormatResult:  # noqa: ARG002
        return FormatResult(format=self.fmt, status=self.status, layout=None if self.fmt == "unknown" else f"{self.fmt}/x",  # type: ignore[arg-type]
                            similarity=0.3 if self.status == "unknown" else 0.9, margin=0.0 if self.status == "unknown" else 0.5,
                            index_version="test", reasons=["fixed"])


@pytest.fixture()
def client_with(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    from api.main import create_app
    from core.db import get_engine
    from core.orchestrator import Orchestrator
    from tests.test_api_e2e import FakeComponents, login, set_role_passwords

    set_role_passwords(monkeypatch)
    opened: list[TestClient] = []

    def make(identifier: object | None):  # noqa: ANN202
        comps = FakeComponents(None)
        comps.format_identifier = identifier
        orc = Orchestrator(get_engine(tmp_path / f"app_{id(identifier)}.db"), comps, store_dir=tmp_path / "store",
                           clock=lambda: dt.date(2026, 11, 25))
        client = TestClient(create_app(orchestrator=orc, serve_frontend=False))
        client.__enter__()
        opened.append(client)
        client.headers.update(login(client, "uploader"))
        return client
    yield make
    for c in opened:
        c.__exit__(None, None, None)


def _upload(client: TestClient, fmt: str | None = None) -> dict:
    from tests.test_api_e2e import _png

    data = {"mode": "presenting", **({"format": fmt} if fmt else {})}
    r = client.post("/cheques", files={"file": ("c.png", _png(), "image/png")}, data=data)
    assert r.status_code == 202, r.text
    cid = r.json()["id"]
    for _ in range(400):
        res = client.get(f"/cheques/{cid}").json()
        if res["stage"] in ("DECIDED", "FAILED"):
            return res
        time.sleep(0.05)
    raise AssertionError("timeout")


def test_unknown_format_routes_to_review(client_with) -> None:  # noqa: ANN001
    res = _upload(client_with(_FixedIdentifier("unknown", "unknown")))
    assert res["format"]["format"] == "unknown" and res["format"]["status"] == "unknown"
    fm = next(c for c in res["checks"] if c["rule_id"] == "FM-01")
    assert fm["outcome"] == "fail_unverified"
    assert res["decision"]["outcome"] == "NEEDS_REVIEW"  # an unknown layout is never auto-approved


def test_identified_format_recorded_with_evidence(client_with) -> None:  # noqa: ANN001
    c = client_with(_FixedIdentifier("cts2010_synthetic", "identified"))
    res = _upload(c)
    assert res["format"]["status"] == "identified" and res["format"]["selection"] == "automatic"
    assert next(x for x in res["checks"] if x["rule_id"] == "FM-01")["outcome"] == "pass"
    assert res["decision"]["outcome"] == "APPROVED"  # CTS-2010 path behaves as before
    assert c.get("/cheques").json()[0]["format"] == "cts2010_synthetic"


def test_manual_selection_attributed_and_contradiction_flagged(client_with) -> None:  # noqa: ANN001
    c = client_with(_FixedIdentifier("cts2010_synthetic", "identified"))
    res = _upload(c, "idrbt")
    f = res["format"]
    assert f["status"] == "manual" and f["format"] == "idrbt" and f["automatic_prediction"]["format"] == "cts2010_synthetic"
    assert res["format_requested"] == "idrbt"
    assert next(x for x in res["checks"] if x["rule_id"] == "FM-01")["outcome"] == "fail_unverified"
    c.headers.update(__import__("tests.test_api_e2e", fromlist=["login"]).login(c, "auditor"))
    ev = c.get(f"/cheques/{res['id']}/audit").json()["events"]
    sel = next(e for e in ev if e["action"] == "cheque.format_selected")
    assert sel["actor"] == "uploader" and sel["payload"]["automatic"]["format"] == "cts2010_synthetic"


def test_identifier_unavailable_keeps_extraction_but_routes_to_review(client_with) -> None:  # noqa: ANN001
    """Phase 7: extraction still runs the original CTS-2010 call, but without an established format the cheque is
    never approved automatically (FM-01 required; the decision engine also refuses)."""
    res = _upload(client_with(None))
    assert res["format"]["status"] == "unavailable"
    assert next(x for x in res["checks"] if x["rule_id"] == "FM-01")["outcome"] == "not_checked"
    assert res["decision"]["outcome"] == "NEEDS_REVIEW" and res["decision"]["deciding_rule"] == "FM-01"
    assert all(x["outcome"] == "not_checked" for x in res["checks"] if x["scope"] != "universal")


def test_invalid_format_rejected(client_with) -> None:  # noqa: ANN001
    from tests.test_api_e2e import _png

    c = client_with(None)
    r = c.post("/cheques", files={"file": ("c.png", _png(), "image/png")}, data={"mode": "presenting", "format": "cts2099"})
    assert r.status_code == 400 and json.loads(r.text)["detail"] == "invalid format"
