"""Real end-to-end: real models (GPU) + mock bank over real HTTP, synthetic cheques, both modes.

Skipped automatically when the active detector / fonts / CUDA / synthetic data are not available.
Run explicitly:  python -m pytest -q tests/test_e2e_real.py -s
"""

from __future__ import annotations

import datetime as dt
import json
import socket
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
SEED = REPO / "data" / "synth" / "v1" / "bank_seed.json"
TEST_GT = REPO / "data" / "synth" / "v1" / "test" / "gt.jsonl"


def _available() -> str | None:
    try:
        import torch
    except ImportError:
        return "torch missing"
    if not torch.cuda.is_available():
        return "CUDA not available"
    from cv_core.model_registry import ModelRegistry

    if ModelRegistry(REPO / "models" / "registry.json").get_active("field_detector") is None:
        return "no active field detector"
    if not SEED.is_file() or not TEST_GT.is_file():
        return "synthetic dataset missing"
    return None


pytestmark = [pytest.mark.slow, pytest.mark.skipif(_available() is not None, reason=str(_available()))]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory):  # noqa: ANN201
    import uvicorn

    from core.components import Components
    from core.db import get_engine
    from core.orchestrator import Orchestrator
    from mock_bank.app import create_app as create_bank
    from mock_bank.seed import seed

    tmp = tmp_path_factory.mktemp("e2e")
    seed(SEED, tmp / "bank.db")
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(create_bank(str(tmp / "bank.db")), host="127.0.0.1", port=port, log_level="warning"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    comps = Components.load(REPO / "models" / "registry.json", f"http://127.0.0.1:{port}")
    recs = [json.loads(l) for l in open(TEST_GT, encoding="utf-8")]
    today = dt.date.fromisoformat(recs[0]["fields"]["date"]["normalised"]["date_iso"]) + dt.timedelta(days=5)
    orc = Orchestrator(get_engine(tmp / "app.db"), comps, store_dir=tmp / "store", clock=lambda: today)
    yield orc, comps, recs, tmp
    server.should_exit = True


def test_synthetic_cheque_both_modes(stack) -> None:  # noqa: ANN001
    orc, comps, recs, _ = stack
    r = recs[0]
    data = (TEST_GT.parent / r["image_path"]).read_bytes()
    assert comps.health()["mock_bank"]["ready"]
    results = {}
    for mode in ("presenting", "paying"):
        cid = orc.submit(data, "c.jpg", mode)
        orc.enqueue(cid).result(timeout=300)
        res = orc.result(cid)
        assert res["stage"] == "DECIDED", res.get("stage")
        results[mode] = res
        checks = {c["rule_id"]: c for c in res["checks"]}
        crit = orc.rules.cfg["critical_fields"][mode]
        if res["decision"]["outcome"] == "APPROVED":  # invariant holds on real data too
            assert all(res["fields"][f]["state"] == "confident" for f in crit)
        if mode == "presenting":
            assert all(checks[x]["outcome"] == "not_applicable" for x in ("AC-01", "AC-04", "SG-01"))
        else:
            # the bank was really consulted over HTTP (or the check says why not)
            assert checks["AC-01"]["outcome"] in ("pass", "fail_unverified", "fail_verified", "not_checked")
            assert "component_unavailable" not in checks["AC-01"]["reason"]
        print(mode, res["decision"]["outcome"], res["decision"]["reasons"][:3])
    assert results["presenting"]["fields"]["account_number"]["value"]


def _render_mismatch(tmp: Path) -> bytes:
    """A test-split cheque whose words say one amount and figures another (no augmentation)."""
    import yaml

    from synth.generate import font_pools, load_config, plan_accounts, resolve_assets
    from synth.handwriting import SignatureStyle  # noqa: F401
    from synth.micr import MicrFields
    from synth.names import FICTIONAL_BANKS
    from synth.numwords import WordStyle, amount_to_figures, amount_to_words
    from synth.render import ChequeSpec, HandwrittenContent, render_cheque

    cfg = load_config(REPO / "config" / "synth.yaml")
    cfg["fonts"]["dir"] = str(REPO / "data" / "fonts")
    cfg["micr"]["micr_font_path"] = str(REPO / "data" / "fonts" / "micr" / "GnuMICR.otf")
    assets = resolve_assets(cfg)
    acc = plan_accounts(cfg, assets, "test", 500, font_pools(cfg, assets)["test"])[0]
    rec = acc.record
    fam = "Caveat" if "Caveat" in assets.hand_fonts else next(iter(assets.hand_fonts))
    fp = (fam, assets.hand_fonts[fam])
    hand = HandwrittenContent(
        payee="Anita Traders", words=amount_to_words(1_00_000 * 100, WordStyle()), figures=amount_to_figures(75_000 * 100),
        date=dt.date(2026, 11, 20), fonts={k: fp for k in ("payee", "words", "figures", "date", "crossing")},
        ink_rgb=(20, 40, 140), signature=acc.signature_styles[0], strike_bearer=False, crossing=False, crossing_text=None,
        words_force_break=False, params={"size_factor": 1.0, "slant": 0.0, "slant_jitter": 1.0, "size_jitter": 0.03, "wobble": 1.0, "stroke": 0})
    spec = ChequeSpec(bank=FICTIONAL_BANKS[acc.bank_index], branch=acc.branch_area, city=acc.city, state=acc.state, ifsc=rec.ifsc,
                      account_number=rec.account_number, account_type=rec.account_type, holders=rec.holders,
                      micr=MicrFields(cheque_number=rec.cheque_book_start, micr_code=rec.micr_code,
                                      account_short=rec.account_number[-6:], txn_code="10"),
                      micr_fonts=assets.micr, printed=acc.printed, pantograph_seed=acc.pantograph_seed, hand=hand)
    img = render_cheque(spec, 7.92, np.random.default_rng(0)).image
    _ = yaml  # keep import local
    return cv2.imencode(".png", cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR))[1].tobytes()


def test_words_figures_mismatch_real(stack) -> None:  # noqa: ANN001
    orc, comps, recs, tmp = stack
    data = _render_mismatch(tmp)
    for mode in ("presenting", "paying"):
        cid = orc.submit(data, "m.png", mode)
        orc.enqueue(cid).result(timeout=300)
        res = orc.result(cid)
        ex01 = next(c for c in res["checks"] if c["rule_id"] == "EX-01")
        w, f = res["fields"]["amount_words"], res["fields"]["amount_figures"]
        both_conf = w["state"] == "confident" and f["state"] == "confident"
        print(mode, "words", w["value"], w["state"], "| figures", f["value"], f["state"], "| EX-01", ex01["outcome"],
              "| decision", res["decision"]["outcome"])
        if ex01["outcome"] == "fail_verified":
            assert both_conf and res["decision"]["outcome"] == "REJECTED"
        else:
            assert res["decision"]["outcome"] != "APPROVED"
            if ex01["outcome"] in ("fail_unverified", "not_checked"):
                assert res["decision"]["outcome"] == "NEEDS_REVIEW"
