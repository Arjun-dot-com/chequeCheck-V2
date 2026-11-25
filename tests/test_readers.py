"""Reader tests without model weights: parsers, geometry helpers, policies, extraction wiring with fakes."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

from cv_core.readers.amount_figures import parse_amount_figures, read_amount_figures
from cv_core.readers.base import Candidate, ReadResult, Thresholds
from cv_core.readers.date import combine_box_digits, digit_options, find_date_boxes, parse_date_text, read_date
from cv_core.readers.fallback import maybe_cascade
from cv_core.readers.htr import combine_lines, split_lines
from cv_core.readers.micr import MicrReader, parse_micr
from cv_core.readers.payee import match_against, normalise_payee, read_payee
from cv_core.readers.printed import ifsc_lookup_evidence, parse_account_number, parse_ifsc, read_ifsc

REPO = Path(__file__).resolve().parents[1]
MICR_FONT = REPO / "data" / "fonts" / "micr" / "GnuMICR.otf"
TH = Thresholds(version="t", calibration="synthetic_only",
                thresholds={"amount_figures": 0.8, "date": 0.8, "payee": 0.8, "ifsc": 0.8, "micr_line": 0.5})


# ------------------------------------------------------------------ figures
@pytest.mark.parametrize("text,paise", [
    ("1,25,000/-", 12_500_000), ("₹ 1,25,000.50", 12_500_050), ("Rs. 500/=", 50_000), ("125000", 12_500_000),
    ("125,000", 12_500_000), ("12,34,567.5", 123_456_750), ("7.00", 700), ("1O,000/-", 1_000_000), ("99,99,999/-", 999_999_900),
    ("INR 45", 4_500), ("2,500 -", 250_000), ("2,34,3161-", 23_431_600), ("6,652I-", 665_200), ("1,001-", 100_100),
])
def test_figures_ok(text: str, paise: int) -> None:
    r = parse_amount_figures(text)
    assert r.ok and r.amount_paise == paise


@pytest.mark.parametrize("text", ["", "abc", "1,2,3", "12,34,5678", "0/-", "1.234", "05,000", "one lakh"])
def test_figures_fail(text: str) -> None:
    assert not parse_amount_figures(text).ok


def test_figures_rerank() -> None:
    res = read_amount_figures([Candidate(text="1,25,0OO", score=0.9), Candidate(text="1,25,000/-", score=0.85)], TH)
    assert res.value_normalised == 12_500_000 and res.state == "confident"


# ------------------------------------------------------------------ date
@pytest.mark.parametrize("text,iso", [("25112026", "2026-11-25"), ("25/11/2026", "2026-11-25"), ("5-1-2026", "2026-01-05"),
                                      ("2 5 1 1 2 0 2 6", "2026-11-25"), ("O1O12O26", "2026-01-01")])
def test_date_parse_ok(text: str, iso: str) -> None:
    assert parse_date_text(text)[0] == iso


@pytest.mark.parametrize("text", ["31022026", "25131999", "251120", "2511202", "25111890"])
def test_date_parse_fail(text: str) -> None:
    iso, err, _ = parse_date_text(text)
    assert iso is None and err


def test_find_date_boxes_and_combine() -> None:
    img = np.full((80, 500, 3), 255, np.uint8)
    for i in range(8):
        x = 20 + i * 57
        cv2.rectangle(img, (x, 10), (x + 50, 70), (0, 0, 0), 2)
        cv2.putText(img, str(i % 10), (x + 15, 55), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (200, 0, 0), 2)
    cells = find_date_boxes(img)
    assert len(cells) == 8 and all(cells[i][0] < cells[i + 1][0] for i in range(7))
    # digits 2 5 | 1 1 | 2 0 2 6 with a wrong-but-likely 2nd option on day: '3' would give an invalid day 35
    opts = [[("3", 0.9), ("2", 0.6)], [("5", 0.9)], [("1", 0.9)], [("1", 0.9)], [("2", 0.9)], [("0", 0.9)], [("2", 0.9)], [("6", 0.9)]]
    cands = combine_box_digits(opts, 2000, 2099)
    assert cands[0].parsed == "2026-11-25"  # invalid 35-11 combination is skipped
    assert 0 < cands[0].score < 0.9
    assert digit_options([Candidate(text="O", score=0.7), Candidate(text="8.", score=0.2)]) == [("0", 0.7), ("8", 0.2)]


def test_read_date_best_valid_path_and_disagreement() -> None:
    box = [Candidate(text="25112026", score=0.9, parsed="2026-11-25", meta={"source": "per_box"})]
    line = [Candidate(text="26/11/2026", score=0.95)]
    r = read_date(box, line, TH)
    assert r.value_normalised == "2026-11-26" and any("disagrees" in x for x in r.reasons)
    r_box = read_date(box, [Candidate(text="26/11/2026", score=0.6)], TH)
    assert r_box.value_normalised == "2026-11-25"


def test_remove_box_lines_keeps_digits() -> None:
    from cv_core.readers.date import remove_box_lines

    img = np.full((80, 500, 3), 255, np.uint8)
    for i in range(8):
        cv2.rectangle(img, (20 + i * 57, 10), (70 + i * 57, 70), (0, 0, 0), 2)
    cv2.putText(img, "2", (35, 55), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 3)
    out = remove_box_lines(img)
    assert (out[10, 100:400] == 255).all()  # top grid line removed
    assert (out[30:60, 35:60] < 128).any()  # digit stroke kept
    r2 = read_date(None, [Candidate(text="hello", score=0.99)], TH)
    assert r2.value_normalised is None and r2.state == "uncertain"


# ------------------------------------------------------------------ payee
def test_payee_and_match_evidence_does_not_overwrite() -> None:
    r = read_payee([Candidate(text="  ravi  kumar. ", score=0.92), Candidate(text="Ravi Kumari", score=0.5)], TH)
    assert r.value_normalised == "RAVI KUMAR" and r.state == "confident"
    ev = match_against(r, ["Ravi Kumar", "Someone Else"])
    assert ev["type"] == "payee_match" and ev["outcome"] == "match" and ev["best_name"] == "Ravi Kumar"
    assert r.value_normalised == "RAVI KUMAR" and r.evidence == []  # untouched
    assert match_against(r, ["Totally Different"])["outcome"] == "no_match"
    assert match_against(r, [])["outcome"] == "not_checked"
    assert normalise_payee("m/s. abc  traders,") == "M/S. ABC TRADERS"


# ------------------------------------------------------------------ printed
@pytest.mark.parametrize("text,ifsc", [("XKLB0123456", "XKLB0123456"), ("IFSC: XKLB0123456", "XKLB0123456"),
                                       ("XKLBO123456", "XKLB0123456"), ("XK1B0I23456", "XKIB0123456"),
                                       ("xklb 0123 456", "XKLB0123456"), ("SBIN0O01234", "SBIN0001234")])
def test_ifsc_corrections(text: str, ifsc: str) -> None:
    p = parse_ifsc(text)
    assert p.ok and p.ifsc == ifsc


@pytest.mark.parametrize("text", ["XKLB123456", "XKLBX123456", "12345678901"])
def test_ifsc_fail(text: str) -> None:
    assert not parse_ifsc(text).ok


def test_ifsc_lookup(tmp_path: Path) -> None:
    assert ifsc_lookup_evidence("XKLB0123456", None)["outcome"] == "not_checked"
    assert ifsc_lookup_evidence("XKLB0123456", str(tmp_path / "missing.csv"))["outcome"] == "not_checked"
    master = tmp_path / "IFSC.csv"
    master.write_text("BANK,IFSC,BRANCH\nX,XKLB0123456,Y\n", encoding="utf-8")
    assert ifsc_lookup_evidence("XKLB0123456", str(master))["outcome"] == "pass"
    assert ifsc_lookup_evidence("XKLB0999999", str(master))["outcome"] == "fail_unverified"
    r = read_ifsc([Candidate(text="XKLB0123456", score=0.95)], TH, None)
    assert r.evidence[0]["outcome"] == "not_checked" and r.state == "confident"


def test_account_number_repeat_run_guard() -> None:
    from cv_core.readers.printed import read_account_number

    th = Thresholds(version="t", calibration="synthetic_only", thresholds={"account_number": 0.5})
    r = read_account_number([Candidate(text="9000000003", score=0.94)], th)
    assert r.value_normalised == "9000000003" and r.state == "uncertain" and any("identical digits" in x for x in r.reasons)
    ok = read_account_number([Candidate(text="1336933548146", score=0.96)], th)
    assert ok.state == "confident"


def test_account_number() -> None:
    assert parse_account_number("A/c No. 1234 5678 9012")[0] == "123456789012"
    assert parse_account_number("12345O789012")[0] == "123450789012"  # O -> 0 look-alike
    assert parse_account_number("1234")[0] is None


# ------------------------------------------------------------------ MICR (optical)
def test_parse_micr_layouts() -> None:
    p, _ = parse_micr("⑆123456⑆ ⑈400701002⑈ 548146 31")
    assert p and p["layout"] == "synthetic_v1" and p["city_code"] == "400" and p["bank_code"] == "701"
    p2, _ = parse_micr("⑈123456⑈ 400701002⑆ 548146⑈ 31")
    assert p2 and p2["layout"] == "india_cts" and p2["cheque_number"] == "123456"
    assert parse_micr("⑆12345⑆")[0] is None


@pytest.mark.skipif(not MICR_FONT.is_file(), reason="GnuMICR font missing")
def test_micr_optical_read_rendered_line() -> None:
    from synth.micr import MicrFields, MicrFonts, draw_micr

    img = Image.new("RGB", (1000, 80), (250, 250, 245))
    f = MicrFields(cheque_number="153278", micr_code="462706957", account_short="548146", txn_code="31")
    draw_micr(img, f, 2.0, 7.5, 7.92, MicrFonts(mode="e13b", font_path=str(MICR_FONT)))
    crop = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    r = MicrReader(str(MICR_FONT)).read(crop, TH)
    assert r.value_normalised["cheque_number"] == "153278" and r.value_normalised["micr_code"] == "462706957"  # type: ignore[index]
    assert any("optical read" in x and "NOT verified" in x for x in r.reasons)
    assert 0.5 <= (r.confidence or 0) <= 1.0


# ------------------------------------------------------------------ HTR helpers
def test_split_lines_and_combine() -> None:
    img = np.full((120, 400, 3), 255, np.uint8)
    cv2.putText(img, "One Lakh Twenty", (5, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)
    cv2.putText(img, "Five Thousand", (5, 100), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)
    bands = split_lines(img)
    assert len(bands) == 2 and bands[0][1] <= bands[1][0] + 1
    one = np.full((50, 400, 3), 255, np.uint8)
    cv2.putText(one, "Five", (5, 35), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)
    assert split_lines(one) == [(0, 50)]
    l1 = [Candidate(text="a", score=0.9, meta={"n_tokens": 3}), Candidate(text="b", score=0.5, meta={"n_tokens": 3})]
    l2 = [Candidate(text="c", score=0.8, meta={"n_tokens": 1})]
    comb = combine_lines([l1, l2])
    assert comb[0].text == "a c"
    assert comb[0].score == pytest.approx(np.exp((3 * np.log(0.9) + np.log(0.8)) / 4))


# ------------------------------------------------------------------ policies
def test_threshold_states() -> None:
    th = Thresholds(version="t", calibration="synthetic_only", thresholds={"payee": 0.9, "date": None})
    assert th.state_for("payee", 0.95, True)[0] == "confident"
    assert th.state_for("payee", 0.85, True)[0] == "uncertain"
    assert th.state_for("date", 0.999, True)[0] == "uncertain"  # no threshold -> never confident
    assert th.state_for("payee", None, True)[0] == "uncertain"
    with pytest.raises(ValueError):
        ReadResult(field="x", state="confident", confidence=100.0)
    loaded = Thresholds.load(REPO / "config" / "thresholds.yaml")
    assert loaded.version


def test_cascade_policy() -> None:
    r = ReadResult(field="payee", state="uncertain", raw_text="Ravi", value_normalised="RAVI", confidence=0.4)

    class Agree:
        name = "fake-vlm"

        def read(self, field: str, crop: np.ndarray) -> str | None:
            return "ravi"

    crop = np.zeros((5, 5, 3), np.uint8)
    assert maybe_cascade(r.model_copy(deep=True), crop, {"fallback": {"enabled": False}}, Agree()).evidence == []
    cfg = {"fallback": {"enabled": True, "critical_fields": ["payee"]}}
    out = maybe_cascade(r.model_copy(deep=True), crop, cfg, Agree())
    assert out.evidence[0]["outcome"] == "agrees" and out.confidence == 0.4 and out.state == "uncertain"
    conf = r.model_copy(deep=True, update={"state": "confident"})
    assert maybe_cascade(conf, crop, cfg, Agree()).evidence == []  # only uncertain fields are cascaded
    noop = maybe_cascade(r.model_copy(deep=True), crop, cfg)  # default no-op recogniser
    assert noop.evidence[0]["outcome"] == "not_checked" and noop.value_normalised == "RAVI"


def test_select_threshold() -> None:
    from calibrate_thresholds import select_threshold

    pairs = [(0.99, True)] * 50 + [(0.9, True)] * 40 + [(0.8, False)] * 5 + [(0.7, True)] * 10 + [(0.5, False)] * 20
    t, d = select_threshold(pairs, 0.99, 30)
    assert t == 0.9 and d["n_confident"] == 90 and d["accuracy_at_threshold"] == 1.0
    t2, d2 = select_threshold([(0.9, False)] * 40, 0.99, 30)
    assert t2 is None and "no threshold" in d2["reason"]
