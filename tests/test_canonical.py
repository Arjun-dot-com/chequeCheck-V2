"""Phase 4: canonical field representation - missing / optional / unsupported / not-applicable fields, normalisation
rules, derived fields, provenance verification (incl. tampering) and human corrections that never erase the original."""

from __future__ import annotations

import datetime as dt
import hashlib
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.canonical import CANONICAL_FIELDS, SCHEMA_VERSION, UNSUPPORTED, build, verify_provenance
from cv_core.readers.base import Candidate, ReadResult


def rr(field: str, value: object, state: str = "confident", conf: float | None = 0.95, raw: str | None = None,
       crop: tuple[str, str] | None = None, lines: list[str] | None = None, source: str = "detector") -> ReadResult:
    text = raw if raw is not None else str(value)
    det = {"step": "detect", "source": source, "box": [10, 20, 110, 60], "input_image_sha256": "i" * 64,
           "crop_sha256": crop[0] if crop else "c" * 64, "crop_path": crop[1] if crop else None,
           "detector": {"model_id": "det@1"}, "detector_score": 0.9, "threshold": 0.25}
    cand = Candidate(text=text, score=conf, parsed=value, meta={"source": "unconstrained", **({"lines": lines} if lines else {})})
    return ReadResult(field=field, raw_text=text, value_normalised=value, state=state, confidence=conf,  # type: ignore[arg-type]
                      calibration="synthetic_only", candidates=[cand], model_ids=[f"reader-{field}@1"],
                      provenance=[{"step": "preprocess"}, det, {"step": f"{field}.select", "chosen_rank": 0}])


def full(**over: ReadResult) -> dict[str, ReadResult]:
    base = {
        "payee": rr("payee", "ANITA TRADERS", raw="anita Tradrs"),  # original spelling kept in raw_text
        "amount_words": rr("amount_words", 7_500_000, raw="Seventy five thousand only"),
        "amount_figures": rr("amount_figures", 7_500_000, raw="75,000/-"),
        "date": rr("date", "2026-11-20", raw="20112026"),
        "ifsc": rr("ifsc", "XKLB0123456"),
        "account_number": rr("account_number", "123456789012"),
        "bank_block": rr("bank_block", "KAVERI LANTERN BANK MG ROAD BRANCH, PUNE", lines=["KAVERI LANTERN BANK", "MG ROAD BRANCH, PUNE"]),
        "micr_line": rr("micr_line", {"cheque_number": "000105", "micr_code": "400701002", "account_short": "789012", "txn_code": "10"},
                        raw="⑆000105⑆ ⑈400701002⑈ 789012 10"),
        "signature": ReadResult(field="signature", state="unsupported", provenance=rr("x", 1).provenance, reasons=["assessed by SG-01"]),
    }
    base.update(over)
    return base


# ------------------------------------------------------------------ schema shape & statuses
def test_all_17_fields_always_present_with_explicit_status() -> None:
    rec = build(full(), fmt="cts2010_synthetic", mode="presenting", image={"sha256": "i" * 64})
    assert rec.schema_version == SCHEMA_VERSION and tuple(rec.fields) == CANONICAL_FIELDS and len(CANONICAL_FIELDS) == 17
    for name, f in rec.fields.items():
        assert f.status in ("confident", "uncertain", "not_detected", "unsupported", "not_applicable", "not_checked"), name
        assert f.source_format == "cts2010_synthetic"
    for name in UNSUPPORTED:  # capability gaps are "unsupported", never empty successes
        assert rec.field(name).status == "unsupported" and rec.field(name).value is None and rec.field(name).reasons


def test_missing_reader_result_is_not_checked_with_reason() -> None:
    fields = full()
    del fields["ifsc"]
    rec = build(fields, fmt="idrbt")
    assert rec.field("ifsc").status == "not_checked" and "no ifsc result" in rec.field("ifsc").reasons[0]


def test_recapture_means_nothing_was_read_not_that_fields_are_empty() -> None:
    rec = build({}, fmt="cts2010_synthetic", not_read_reason="extraction was not run: image quality failed (RECAPTURE)")
    for name, f in rec.fields.items():
        if name in UNSUPPORTED:
            continue
        assert f.status == "not_checked" and "RECAPTURE" in f.reasons[0], name


def test_not_applicable_only_from_config() -> None:
    rec = build(full(), fmt="idrbt", applicability={"idrbt": {"bearer_status": "leaf has no bearer clause (example)"}})
    assert rec.field("bearer_status").status == "not_applicable" and rec.field("bearer_status").reasons == ["leaf has no bearer clause (example)"]
    assert build(full(), fmt="cts2010_synthetic", applicability={"idrbt": {"payee": "x"}}).field("payee").status == "confident"


def test_not_detected_field_stays_not_detected() -> None:
    nd = ReadResult(field="account_number", state="not_detected", reasons=["no detector box and no usable template region"])
    f = build(full(account_number=nd), fmt="idrbt").field("account_number")
    assert f.status == "not_detected" and f.value is None and f.confidence is None


# ------------------------------------------------------------------ normalisation rules
def test_original_text_kept_beside_normalised_values() -> None:
    rec = build(full(), fmt="cts2010_synthetic")
    assert rec.field("payee").raw_text == "anita Tradrs" and rec.field("payee").value == "ANITA TRADERS"
    assert rec.field("amount_figures").raw_text == "75,000/-" and rec.field("amount_figures").value == 7_500_000
    assert isinstance(rec.field("amount_paise").value, int)  # money is integer paise


def test_invalid_date_is_never_repaired() -> None:
    bad = rr("date", None, state="uncertain", conf=0.7, raw="31042046")
    bad.reasons.append("no candidate is a valid calendar date")
    f = build(full(date=bad), fmt="idrbt").field("date")
    assert f.value is None and f.raw_text == "31042046" and f.status == "uncertain"


def test_amount_paise_rules() -> None:
    ok = build(full(), fmt="x").field("amount_paise")
    assert ok.value == 7_500_000 and ok.status == "confident" and ok.provenance.derived_from == ["amount_words", "amount_figures"]
    unc = build(full(amount_words=rr("amount_words", 7_500_000, state="uncertain")), fmt="x").field("amount_paise")
    assert unc.value == 7_500_000 and unc.status == "uncertain"
    diff = build(full(amount_figures=rr("amount_figures", 9_900_000)), fmt="x").field("amount_paise")
    assert diff.value is None and diff.status == "uncertain" and "EX-01" in diff.reasons[0]  # never picks a side
    one = build(full(amount_figures=rr("amount_figures", None, state="uncertain", conf=None, raw="10,000ly")), fmt="x").field("amount_paise")
    assert one.value == 7_500_000 and one.status == "uncertain" and "not corroborated" in one.reasons[0]
    nd = ReadResult(field="amount_words", state="not_detected")
    none = build(full(amount_words=nd, amount_figures=ReadResult(field="amount_figures", state="not_detected")), fmt="x").field("amount_paise")
    assert none.value is None and none.status == "not_detected"


def test_derived_micr_and_bank_fields() -> None:
    rec = build(full(), fmt="cts2010_synthetic")
    assert rec.field("cheque_number").value == "000105" and rec.field("micr_code").value == "400701002"
    assert rec.field("cheque_number").provenance.derived_from == ["micr_line"]
    assert "magnetic ink not verified" in " ".join(rec.field("micr_code").reasons)
    assert rec.field("bank_name").value == "KAVERI LANTERN BANK" and rec.field("bank_branch").value == "MG ROAD BRANCH, PUNE"
    # a MICR line that does not parse never yields a confident cheque number
    bad = rr("micr_line", None, state="confident", raw="⑈120613⑈ 500015048⑆")
    assert build(full(micr_line=bad), fmt="idrbt").field("cheque_number").status == "uncertain"
    # a one-line bank block: branch is not guessed
    one = build(full(bank_block=rr("bank_block", "ATGST 500014", state="uncertain")), fmt="idrbt")
    assert one.field("bank_branch").value is None and "could not be separated" in one.field("bank_branch").reasons[0]


def test_signature_image_is_a_region_never_an_authenticity_claim() -> None:
    f = build(full(), fmt="x").field("signature_image")
    assert f.status == "uncertain" and f.value == {"crop_sha256": "c" * 64, "crop_path": None}
    assert "never authenticity" in " ".join(f.reasons)


# ------------------------------------------------------------------ provenance
def test_provenance_chain_fields() -> None:
    f = build(full(), fmt="cts2010_synthetic", detections={"payee": {"box_in_original": [1, 2, 3, 4]}}).field("payee")
    pv = f.provenance
    assert f.box == [1.0, 2.0, 3.0, 4.0]  # ORIGINAL image coordinates preferred
    assert pv.image_sha256 == "i" * 64 and pv.crop_sha256 == "c" * 64 and pv.region_source == "detector"
    assert pv.detector["model"] == {"model_id": "det@1"} and pv.readers == ["reader-payee@1"]
    assert pv.chosen_candidate_source == "unconstrained" and "payee.select" in pv.steps


def test_verify_provenance_detects_tampering(tmp_path: Path) -> None:
    img = tmp_path / "cheque.png"
    img.write_bytes(b"image-bytes")
    crop = tmp_path / "crop.png"
    crop.write_bytes(b"crop-bytes")
    sha = hashlib.sha256(b"crop-bytes").hexdigest()
    rec = build(full(payee=rr("payee", "X", crop=(sha, str(crop)))), fmt="x", image={"sha256": hashlib.sha256(b"image-bytes").hexdigest()})
    assert verify_provenance(rec, img) == []
    crop.write_bytes(b"changed")
    assert any("crop file does not match" in p for p in verify_provenance(rec, img))
    img.write_bytes(b"other")
    assert any("image file does not match" in p for p in verify_provenance(rec, img))
    rec.field("payee").provenance.readers = []
    assert any("no reader" in p for p in verify_provenance(rec))


# ------------------------------------------------------------------ end to end: stored records, human correction
@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    from api.main import create_app
    from core.db import get_engine
    from core.orchestrator import Orchestrator
    from tests.test_api_e2e import FakeComponents, good_fields, login, set_role_passwords

    set_role_passwords(monkeypatch)
    comps = FakeComponents(None)
    comps.extractor.fields = good_fields(words_state="uncertain")  # -> NEEDS_REVIEW
    orc = Orchestrator(get_engine(tmp_path / "app.db"), comps, store_dir=tmp_path / "store", clock=lambda: dt.date(2026, 11, 25))
    with TestClient(create_app(orchestrator=orc, serve_frontend=False)) as client:
        yield client, login, orc


def _wait(client: TestClient, cid: str) -> dict:
    for _ in range(400):
        r = client.get(f"/cheques/{cid}").json()
        if r["stage"] in ("DECIDED", "FAILED"):
            return r
        time.sleep(0.05)
    raise AssertionError("timeout")


def test_stored_record_and_human_correction_keep_original(env) -> None:  # noqa: ANN001
    from core.canonical import from_db
    from sqlmodel import Session

    from tests.test_api_e2e import _png

    client, login, orc = env
    client.headers.update(login(client, "uploader"))
    cid = client.post("/cheques", files={"file": ("c.png", _png(), "image/png")}, data={"mode": "presenting"}).json()["id"]
    res = _wait(client, cid)
    assert res["decision"]["outcome"] == "NEEDS_REVIEW"
    can0 = client.get(f"/cheques/{cid}/canonical").json()
    assert list(can0["fields"]) == list(CANONICAL_FIELDS) and can0["format"] == "cts2010_synthetic"  # FakeComponents identify CTS-2010 (Phase 7)
    assert can0["fields"]["amount_words"]["status"] == "uncertain" and can0["fields"]["amount_words"]["value"] == 7_500_000
    assert can0["fields"]["payee"]["extracted_at"]  # extraction timestamp from the stage history
    assert client.get("/cheques/nope/canonical").status_code == 404

    client.headers.update(login(client, "reviewer"))
    r = client.post(f"/cheques/{cid}/review", json={"corrections": [{"field": "amount_words", "value": "7500000", "reason": "read on zoom"},
                                                                    {"field": "cheque_number", "value": "000106", "reason": "MICR blur"}],
                                                    "proposed_outcome": "APPROVED", "reason": "verified"})
    assert r.status_code == 200, r.text
    run = r.json()["run"]
    can1 = client.get(f"/cheques/{cid}/canonical", params={"run": run}).json()
    corr = can1["fields"]["amount_words"]["provenance"]["corrections"]
    assert corr and corr[0]["by"] == "reviewer" and corr[0]["reason"] == "read on zoom" and corr[0]["previous_value"] == 7_500_000
    assert can1["fields"]["amount_words"]["confidence"] is None  # a human value has no model score
    assert can1["fields"]["cheque_number"]["value"] == "000106" and can1["fields"]["cheque_number"]["provenance"]["corrections"]
    # the original run is untouched
    assert client.get(f"/cheques/{cid}/canonical").json()["fields"]["cheque_number"]["value"] == "000105"
    with Session(orc.engine) as s:
        r0, r1 = from_db(s, cid, 0), from_db(s, cid, run)
    probs = [p for p in verify_provenance(r1, original=r0) if "correction" in p]
    assert probs == []  # every correction's previous value equals the original model output
    r1.fields["amount_words"].provenance.corrections[0].previous_value = 123
    assert any("previous value" in p for p in verify_provenance(r1, original=r0))
