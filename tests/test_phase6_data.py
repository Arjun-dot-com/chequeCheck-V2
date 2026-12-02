"""Phase 6: dataset loaders, splits, human annotation store, model-card registry, training-data guards."""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
HAS_IDRBT = (REPO / "datasets" / "idrbt" / "annotations" / "labels.csv").is_file()
HAS_SYN = (REPO / "data" / "synth" / "v1" / "test" / "gt.jsonl").is_file()
needs_idrbt = pytest.mark.skipif(not HAS_IDRBT, reason="IDRBT not present")


# ------------------------------------------------------------------ ground truth never reaches runtime code
def test_runtime_code_never_reads_ground_truth() -> None:
    bad = re.compile(r"\bdataio\b|labels\.csv|datasets[/\\]idrbt|data[/\\]printout|_eval[/\\]")
    hits = [f"{p.relative_to(REPO)}:{i}" for pkg in ("api", "core", "cv_core", "validation") for p in (REPO / pkg).rglob("*.py")
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if bad.search(line)]
    assert hits == [], hits


# ------------------------------------------------------------------ loaders
@pytest.mark.skipif(not HAS_SYN, reason="synthetic data not present")
def test_synthetic_loader_keeps_generator_truth() -> None:
    from dataio import load

    s = load("cts2010_synthetic", "test")[0]
    assert s.cheque_format == "cts2010" and s.split == "test" and s.dataset_version.startswith("synth-")
    assert s.fields["amount_words"].provenance.source == "generator" and isinstance(s.fields["amount_words"].value, int)
    assert s.best_box("amount_figures").provenance.status == "exact"
    assert (REPO / s.image_path).is_file()


def test_printout_loader_splits_by_writer() -> None:
    from dataio import load

    ss = load("cts2010_printout")
    if not ss:
        pytest.skip("printouts not present")
    assert {s.split for s in ss if s.groups["writer"] == "1"} == {"dev"}
    assert {s.split for s in ss if s.groups["writer"] == "2"} == {"test"}
    assert all(s.fields["amount_figures"].provenance.source == "source_metadata" for s in ss)


@needs_idrbt
def test_idrbt_split_v2_holds_writers_out_in_both_roles() -> None:
    from dataio import load
    from dataio.splits import IDRBT_HELD_OUT_WRITERS

    tr, te = load("idrbt", "train"), load("idrbt", "test")
    assert (len(tr), len(te)) == (62, 50)
    assert not any({s.groups["writer1"], s.groups["writer2"]} & IDRBT_HELD_OUT_WRITERS for s in tr)
    assert all({s.groups["writer1"], s.groups["writer2"]} & IDRBT_HELD_OUT_WRITERS for s in te)
    assert {s.layout for s in te} == {"idrbt/axis", "idrbt/canara", "idrbt/icici", "idrbt/syndicate"}
    assert not {s.groups["cheque"] for s in tr} & {s.groups["cheque"] for s in te}


@needs_idrbt
def test_idrbt_split_is_frozen_and_matches_the_rule() -> None:
    from dataio import splits

    p = splits.idrbt_split_file()
    if not p.is_file():
        pytest.skip("split not frozen")
    assert json.loads(p.read_text(encoding="utf-8"))["assignment"] == splits.idrbt_rule(splits._idrbt_rows())


@needs_idrbt
def test_idrbt_labels_carry_honest_provenance() -> None:
    from dataio import load

    ss = load("idrbt")
    flagged = [s for s in ss if s.fields["amount_words"].provenance.status == "flagged"]
    assert len(flagged) == 15 and all(s.fields["amount_words"].scoring == "none" and s.fields["amount_words"].value is None for s in flagged)
    assert all(s.fields["payee"].scoring == "tokens" and s.fields["payee"].parts for s in ss)
    assert all("date" not in s.fields or s.fields["date"].provenance.source == "human" for s in ss)  # no invented dates
    for s in ss:
        for f in ("ifsc", "account_number"):
            if f in s.fields:
                assert s.fields[f].provenance.source == "assistant_transcribed"
        for bl in s.boxes.values():
            assert bl[0].provenance.source in ("human", "assistant_generated")


def test_sample_ids_are_unique_across_datasets() -> None:
    from dataio import load_all

    ids = [s.sample_id for ss in load_all().values() for s in ss]
    assert len(ids) == len(set(ids))


# ------------------------------------------------------------------ annotation store + workflow
def test_store_refuses_machine_identities_and_bad_records(tmp_path: Path) -> None:
    from dataio.annotations import make_record, validate_annotator

    for name in ("", "x", "assistant", "Claude", "auto-labeller", "model v2"):
        with pytest.raises(ValueError):
            validate_annotator(name)
    assert validate_annotator(" Priya S ") == "Priya S"
    kw = dict(dataset="idrbt", sample_id="a.tif", kind="box", field="date", annotator="Priya S")
    with pytest.raises(ValueError):
        make_record(**kw, value=[10, 10, 5, 20], status="corrected")  # x1 > x2
    with pytest.raises(ValueError):
        make_record(**kw, value=[1, 1, 9, 9], status="accepted", suggestion={"value": [1, 1, 8, 8], "source": "assistant_generated"})
    with pytest.raises(ValueError):
        make_record(**kw, value=None, status="corrected")
    assert make_record(**kw, value=[1, 2, 3, 4], status="absent")["value"] is None


@needs_idrbt
def test_human_labels_override_without_touching_sources(tmp_path: Path) -> None:
    from dataio import loaders
    from dataio.annotations import AnnotationStore, make_record

    labels = REPO / "datasets" / "idrbt" / "annotations" / "labels.csv"
    before = labels.read_bytes()
    store = AnnotationStore("idrbt", tmp_path / "ann.jsonl")
    s0 = next(loaders._idrbt("train", store))
    img = s0.image_path.split("/")[-1]
    rec = lambda **k: store.append(make_record(dataset="idrbt", sample_id=img, annotator="Priya S", **k))  # noqa: E731
    rec(kind="text", field="date", value="31042016", status="corrected")  # impossible date: kept as written
    rec(kind="box", field="amount_figures", value=[10, 20, 110, 70], status="corrected")
    rec(kind="box", field="signature", value=None, status="absent")
    s = next(x for x in loaders._idrbt("train", store) if x.sample_id == s0.sample_id)
    d = s.fields["date"]
    assert d.text == "31042016" and d.value is None and d.scoring == "none" and d.provenance.annotator == "Priya S"
    b = s.best_box("amount_figures")
    assert b.box == [10, 20, 110, 70] and b.provenance.source == "human"
    assert s.boxes["amount_figures"][1].provenance.source == "assistant_generated"  # suggestion kept as history
    assert s.best_box("signature") is None
    rec(kind="text", field="date", value="30042016", status="corrected")  # latest wins
    s = next(x for x in loaders._idrbt("train", store) if x.sample_id == s0.sample_id)
    assert s.fields["date"].value == "2016-04-30"
    assert labels.read_bytes() == before


@needs_idrbt
def test_review_loop_records_decisions(tmp_path: Path) -> None:
    from dataio import loaders
    from dataio.annotate import pending, review
    from dataio.annotations import AnnotationStore

    store = AnnotationStore("idrbt", tmp_path / "ann.jsonl")
    ss = list(loaders._idrbt("test", store))[:4]
    answers = iter([("accepted", "SUG"), ("skip", None), ("corrected", "12/05/2016"), ("quit", None)])

    def ask_text(s, field, sug):  # noqa: ANN001, ANN202
        st, v = next(answers)
        return (st, sug) if v == "SUG" else (st, v)

    with pytest.raises(ValueError):
        review(ss, store, "assistant", "text", "ifsc", ask_text=ask_text)
    stats = review(ss, store, "Priya S", "text", "ifsc", ask_text=ask_text)
    assert stats == {"accepted": 1, "skipped": 1, "corrected": 1}
    recs = store.records()
    assert [r["status"] for r in recs] == ["accepted", "corrected"]
    assert recs[0]["suggestion"]["source"] == "assistant_transcribed" and all(r["annotator"] == "Priya S" for r in recs)
    assert len(pending(ss, store, "text", "ifsc")) == 2


# ------------------------------------------------------------------ IDRBT box generator fix
def test_line_residue_filter_is_horizontal_only() -> None:
    from eval.idrbt_boxes import _ink_box, _is_line_residue

    assert _is_line_residue(300, 3, 4, 40) and not _is_line_residue(4, 60, 4, 40) and not _is_line_residue(30, 4, 4, 40)
    m = np.zeros((120, 600), np.uint8)
    m[5:8, 0:580] = 255  # frame-line sliver
    m[40:100, 100:110] = 255  # thin handwritten '1'
    m[50:90, 150:250] = 255
    assert _ink_box(m, 0, 0, 20) == [0.0, 5.0, 580.0, 100.0]
    assert _ink_box(m, 0, 0, 20, {"max_thickness": 4, "min_length": 40}) == [100.0, 40.0, 250.0, 100.0]


# ------------------------------------------------------------------ registry model cards
def test_registry_model_card_fields(tmp_path: Path) -> None:
    from cv_core.model_registry import ModelRegistry, hardware_info

    (tmp_path / "models").mkdir()
    f = tmp_path / "models" / "m.bin"
    f.write_bytes(b"weights")
    legacy = {"schema_version": "registry-1.0.0", "models": [{"id": "t:old", "task": "t", "version": "old", "file_path": "models/m.bin",
                                                             "sha256": "0" * 64}]}
    (tmp_path / "models" / "registry.json").write_text(json.dumps(legacy), encoding="utf-8")
    reg = ModelRegistry(tmp_path / "models" / "registry.json")
    assert reg.get("t:old").known_limitations == []  # old entries still load
    hw = hardware_info()
    e = reg.register(task="t", version="v2", file_path=f, name="Test model", architecture="tiny", dataset_version="d-1",
                     training_datasets=[{"dataset": "x", "split": "train", "n": 3}], training_config={"epochs": 1},
                     hardware=hw, known_limitations=["toy"])
    assert e.hardware["python"] and e.dataset_version == "d-1" and reg.get("t:v2").known_limitations == ["toy"]
    with pytest.raises(TypeError):
        reg.register(task="t", version="v3", file_path=f, colour="blue")


def test_registry_entries_have_model_cards() -> None:
    from cv_core.model_registry import ModelRegistry

    reg = ModelRegistry(REPO / "models" / "registry.json")
    for m in reg.list():
        assert m.architecture and m.hardware and m.known_limitations is not None, m.id
        if m.hardware.get("recorded") is False:
            assert "not recorded" in str(m.hardware.get("note"))


# ------------------------------------------------------------------ training-data / evaluation guards
def test_detector_training_data_contains_no_test_sample() -> None:
    man_p = REPO / "data" / "detector_multiformat" / "manifest.json"
    if not man_p.is_file() or not HAS_IDRBT:
        pytest.skip("training data not built")
    from dataio.splits import idrbt_assignment

    asg = idrbt_assignment()
    for e in json.loads(man_p.read_text(encoding="utf-8"))["entries"]:
        if e["dataset"] == "idrbt":
            assert asg[e["sample_id"].split("/", 1)[1]] == "train", e
        else:
            assert "/test_" not in e["sample_id"], e


def test_compare_applies_the_activation_rule(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import eval.model_eval as me

    def rep(words: int, figs: int, silent: int, recall: float) -> dict:
        e2e = {"fields": {"amount_words": {"n": 10, "exact": words, "silent_errors": silent},
                          "amount_figures": {"n": 10, "exact": figs, "silent_errors": 0}}}
        return {"cts2010": {"detection_synthetic": {"date": {"recall@0.5": recall, "median_iou": 0.95}}, "end_to_end": e2e},
                "idrbt": {"end_to_end": e2e}}

    (tmp_path / "reports" / "training").mkdir(parents=True)
    monkeypatch.setattr(me, "REPO", tmp_path)
    for tag, r in {"a": rep(5, 5, 0, 1.0), "better": rep(6, 5, 0, 1.0), "same": rep(5, 5, 0, 1.0),
                   "silent": rep(7, 7, 1, 1.0), "cts_drop": rep(7, 7, 0, 0.98)}.items():
        (tmp_path / "reports" / "training" / f"eval_{tag}.json").write_text(json.dumps(r), encoding="utf-8")
    assert me.compare("a", "better")["activate"]
    assert not me.compare("a", "same")["activate"]  # no measurable gain -> no model change
    assert not me.compare("a", "silent")["activate"]
    assert not me.compare("a", "cts_drop")["activate"]
