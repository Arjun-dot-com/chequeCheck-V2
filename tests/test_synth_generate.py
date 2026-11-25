"""Generator tests: determinism, YOLO label/box validity, held-out fonts, GT + bank-seed consistency."""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
from pathlib import Path

import pytest
import yaml

from synth.generate import generate, load_config
from synth.names import IFSC_RE
from synth.numwords import parse_figures_paise
from synth.schema import YOLO_CLASSES, BankSeed, ChequeGT

REPO = Path(__file__).resolve().parents[1]
FONTS = REPO / "data" / "fonts"

pytestmark = pytest.mark.skipif(
    not (FONTS / "handwriting").is_dir(), reason="fonts missing: run `python -m synth.download_fonts`"
)

COUNTS = {"train": 4, "val": 2, "test": 3}


def _cfg() -> dict:
    cfg = load_config(REPO / "config" / "synth.yaml")
    cfg = copy.deepcopy(cfg)
    cfg["fonts"]["dir"] = str(FONTS)
    cfg["micr"]["micr_font_path"] = str(FONTS / "micr" / "GnuMICR.otf")
    return cfg


def _digest(out: Path) -> dict[str, str]:
    files = sorted(p for p in out.rglob("*") if p.is_file() and p.suffix in {".jpg", ".txt", ".jsonl", ".png", ".json"}
                   and p.name != "manifest.json")
    return {str(p.relative_to(out)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def _load(out: Path, split: str) -> list[ChequeGT]:
    with open(out / split / "gt.jsonl", encoding="utf-8") as fh:
        return [ChequeGT.model_validate_json(l) for l in fh if l.strip()]


@pytest.fixture(scope="module")
def dataset(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("synth_a")
    generate(_cfg(), dict(COUNTS), out, workers=1)
    return out


def test_deterministic_same_seed_and_worker_independent(dataset: Path, tmp_path: Path) -> None:
    out_b = tmp_path / "b"
    generate(_cfg(), dict(COUNTS), out_b, workers=2)  # different worker count, same bytes
    a, b = _digest(dataset), _digest(out_b)
    assert a.keys() == b.keys()
    assert a == b


def test_different_seed_changes_output(dataset: Path, tmp_path: Path) -> None:
    cfg = _cfg()
    cfg["seed"] = cfg["seed"] + 1
    out_c = tmp_path / "c"
    generate(cfg, {"train": 1, "val": 0, "test": 0}, out_c, workers=1)
    assert (out_c / "train/images/train_00000.jpg").read_bytes() != (dataset / "train/images/train_00000.jpg").read_bytes()


def test_yolo_labels_valid_and_match_gt(dataset: Path) -> None:
    for split, n in COUNTS.items():
        recs = _load(dataset, split)
        assert len(recs) == n
        for r in recs:
            img = dataset / split / r.image_path
            assert img.is_file()
            lab = (dataset / split / "labels" / f"{r.image_id}.txt").read_text(encoding="ascii").splitlines()
            classes = [int(l.split()[0]) for l in lab]
            assert classes == sorted(classes)
            # every class present exactly once on a filled cheque
            assert classes == list(range(len(YOLO_CLASSES)))
            for line in lab:
                c, cx, cy, w, h = line.split()
                cx_, cy_, w_, h_ = map(float, (cx, cy, w, h))
                assert 0 < w_ <= 1 and 0 < h_ <= 1
                assert 0 <= cx_ - w_ / 2 + 1e-6 and cx_ + w_ / 2 <= 1 + 1e-6
                assert 0 <= cy_ - h_ / 2 + 1e-6 and cy_ + h_ / 2 <= 1 + 1e-6
                x1, y1, x2, y2 = r.boxes[YOLO_CLASSES[int(c)]][0]
                assert abs((x1 + x2) / 2 / r.image_width - cx_) < 1e-3
                assert abs((y2 - y1) / r.image_height - h_) < 1e-3
            # boxes lie inside the cheque quad's bounding rectangle
            qx = [p[0] for p in r.cheque_quad]
            qy = [p[1] for p in r.cheque_quad]
            for (x1, y1, x2, y2), in r.boxes.values():
                assert min(qx) - 2 <= x1 < x2 <= max(qx) + 2
                assert min(qy) - 2 <= y1 < y2 <= max(qy) + 2


def test_heldout_fonts_only_in_test(dataset: Path) -> None:
    held = set(_cfg()["fonts"]["heldout_test"])
    hand_roles = ("payee", "words", "figures", "date", "crossing", "signature")
    for split in ("train", "val"):
        for r in _load(dataset, split):
            assert not {r.fonts[k] for k in hand_roles} & held, r.image_id
    for r in _load(dataset, "test"):
        assert {r.fonts[k] for k in hand_roles} <= held, r.image_id


def test_gt_values_consistent(dataset: Path) -> None:
    seed = BankSeed.model_validate_json((dataset / "bank_seed.json").read_text(encoding="utf-8"))
    accounts = {a.account_id: a for a in seed.accounts}
    issued = {c.image_id: c for c in seed.cheques}
    for split in COUNTS:
        for r in _load(dataset, split):
            f = r.fields
            paise = f["amount_figures"].normalised["amount_paise"]
            assert isinstance(paise, int) and paise == f["amount_words"].normalised["amount_paise"]
            assert parse_figures_paise(f["amount_figures"].text) == paise
            assert IFSC_RE.match(f["ifsc"].text or "")
            iso = f["date"].normalised["date_iso"]
            assert dt.date.fromisoformat(str(iso)).strftime("%d%m%Y") == f["date"].text
            micr = f["micr_line"].normalised
            acc = accounts[r.account_id or ""]
            assert int(acc.cheque_book_start) <= int(str(micr["cheque_number"])) <= int(acc.cheque_book_end)
            assert micr["micr_code"] == acc.micr_code and micr["account_short"] == acc.account_number[-6:]
            assert f["account_number"].text == acc.account_number
            assert issued[r.image_id].amount_paise == paise
            assert r.signatory_id in {s.signatory_id for s in acc.signatories}
            assert r.flags["micr_font"] == "e13b"
            assert 1 <= len(f["amount_words"].meta["lines"]) <= 2  # type: ignore[arg-type]
    for acc in seed.accounts:
        assert isinstance(acc.balance_paise, int)
        for s in acc.signatories:
            for rel in s.ref_signatures:
                assert (dataset / rel).is_file()


def test_dataset_yaml_class_order(dataset: Path) -> None:
    d = yaml.safe_load((dataset / "dataset.yaml").read_text(encoding="utf-8"))
    assert [d["names"][i] for i in range(9)] == [
        "bank_block", "ifsc", "account_number", "payee", "amount_words", "amount_figures", "date", "signature", "micr_line"]
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["config_version"] == _cfg()["version"]


def test_micr_fallback_is_flagged(tmp_path: Path) -> None:
    cfg = _cfg()
    cfg["micr"]["micr_font_path"] = str(tmp_path / "does_not_exist.otf")
    generate(cfg, {"train": 1, "val": 0, "test": 0}, tmp_path / "fb", workers=1)
    rec = _load(tmp_path / "fb", "train")[0]
    assert rec.flags["micr_font"] == "fallback" and rec.fonts["micr"] == "fallback"
