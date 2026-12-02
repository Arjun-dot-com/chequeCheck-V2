"""Extraction stage: prepare -> detect fields -> field-specific readers -> ReadResults with provenance.

GPU work is batched per cheque: one handwriting (TrOCR-handwritten) batch and one printed
(TrOCR-printed) batch. Template-fallback crops can never produce a ``confident`` read.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import time
from pathlib import Path

import cv2
import numpy as np
from pydantic import BaseModel, Field

from .field_detector import FieldDetection, FieldDetector
from .geometry import prepare_image
from .readers.amount_figures import read_amount_figures
from .readers.amount_words import read_amount_words
from .readers.base import ReadResult, Thresholds, load_readers_config, not_detected
from .readers.corroboration import agree_words_figures, corroborate_amount_figures, merge_alternatives
from .readers.digits import DigitRecognizer
from .readers.date import combine_box_digits, date_window, digit_options, find_date_boxes, read_date, remove_box_lines
from .readers.fallback import SecondRecognizer, maybe_cascade
from .readers.figures_seg import digits_only_image
from .readers.htr import TrOCREngine, combine_lines, line_images, split_lines
from .readers.micr import MicrReader
from .readers.payee import read_payee
from .readers.pen import pen_only, remove_rules_and_tighten
from .readers.printed import read_account_number, read_bank_block, read_ifsc

HANDWRITTEN = ("payee", "amount_words", "amount_figures", "date")
PRINTED = ("ifsc", "account_number", "bank_block")


class ExtractionResult(BaseModel):
    input_sha256: str
    image_size: tuple[int, int]
    preprocessing: list[dict]
    fields: dict[str, ReadResult]
    detections: dict[str, dict] = Field(default_factory=dict)
    timings_ms: dict[str, float] = Field(default_factory=dict)
    vram_peak_mb: float | None = None
    versions: dict[str, str] = Field(default_factory=dict)


def date_window_for(dcfg: dict, reference_date: dt.date | None, enabled: bool = True) -> tuple[dt.date, dt.date] | None:
    """The date plausibility window, or None when disabled (then nothing - not even ``reference_date`` - is used)."""
    if not enabled:
        return None
    ref = reference_date or dt.date.today()
    return date_window(ref, int(dcfg.get("window_months_before", 6)), int(dcfg.get("window_months_after", 6)))


def _supports_constraint(engine: object) -> bool:
    import inspect

    try:
        return "constraint" in inspect.signature(engine.recognize_batch).parameters  # type: ignore[attr-defined]
    except (TypeError, ValueError, AttributeError):
        return False


def _tag(cands: list, source: str) -> list:
    for c in cands:
        c.meta["source"] = source
    return cands


def _words_value(text: str) -> int | None:
    from .readers.amount_words import parse_amount_words

    return parse_amount_words(text).amount_paise


def _figures_value(text: str) -> int | None:
    from .readers.amount_figures import parse_amount_figures

    return parse_amount_figures(text).amount_paise


def _payee_value(text: str) -> str | None:
    from .readers.payee import normalise_payee

    return normalise_payee(text) or None


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class ChequeExtractor:
    def __init__(self, readers_cfg: str | Path | None = None, thresholds: str | Path | None = None,
                 registry: str | Path = "models/registry.json", store_dir: str | Path | None = "data/store",
                 detector: FieldDetector | None = None, htr: TrOCREngine | None = None,
                 printed: TrOCREngine | None = None, micr: MicrReader | None = None,
                 second_recognizer: SecondRecognizer | None = None, build_missing: bool = True,
                 digits: DigitRecognizer | None = None) -> None:
        """``build_missing=False``: components passed as None stay None and their fields are reported
        ``unsupported`` (component_unavailable) — a missing component degrades only its own fields.
        ``digits``: optional date-box digit CNN; without it the TrOCR per-box path is used."""
        self.cfg = load_readers_config(readers_cfg) if readers_cfg else load_readers_config()
        self.thresholds = Thresholds.load(thresholds) if thresholds else Thresholds.load()
        dev = self.cfg.get("device", "auto")
        h, p, m = self.cfg["htr"], self.cfg["printed"], self.cfg["micr"]
        if build_missing:
            detector = detector or FieldDetector.from_registry(registry, device=None if dev == "auto" else dev)
            htr = htr or TrOCREngine(h["model_id"], dev, self.cfg.get("fp16", True), h["num_beams"],
                                     h["num_return_sequences"], h["max_new_tokens"], h.get("length_penalty", 1.0))
            printed = printed or TrOCREngine(p["model_id"], dev, self.cfg.get("fp16", True), p["num_beams"],
                                             p["num_return_sequences"], p["max_new_tokens"], p.get("length_penalty", 1.0))
            micr = micr or MicrReader(m["font_path"], m["transit_char"], m["on_us_char"], m["amount_char"], m["dash_char"])
            if digits is None:
                try:
                    digits = DigitRecognizer.from_registry(registry)
                except (FileNotFoundError, ValueError):
                    digits = None  # optional: TrOCR per-box fallback
        self.detector = detector or FieldDetector(None)  # no detector -> template fallback only (never confident)
        self.htr, self.printed, self.micr = htr, printed, micr
        self.digits = digits
        self.store_dir = Path(store_dir) if store_dir else None
        self.second = second_recognizer
        self.last_detections: dict[str, FieldDetection] = {}  # crops of the most recent extract() (not thread-safe by design: GPU stage runs single-worker)

    # ------------------------------------------------------------------ helpers
    def _store(self, crop: np.ndarray, sha: str) -> str | None:
        if self.store_dir is None or not sha:
            return None
        self.store_dir.mkdir(parents=True, exist_ok=True)
        path = self.store_dir / f"{sha}.png"
        if not path.exists():
            ok, buf = cv2.imencode(".png", crop)
            if ok:
                path.write_bytes(buf.tobytes())
        return str(path).replace("\\", "/")

    def _det_step(self, det: FieldDetection, input_sha: str) -> dict:
        return {"step": "detect", "input_image_sha256": input_sha, "source": det.source, "box": list(det.box),
                "crop_box": list(det.crop_box), "box_in_original": list(det.box_in_original),
                "crop_sha256": det.crop_sha256, "crop_path": self._store(det.crop, det.crop_sha256),
                "detector_confidence": det.confidence, **{k: v for k, v in det.provenance.items() if k != "preprocessing"}}

    # ------------------------------------------------------------------ main
    def extract_file(self, path: str | Path, reference_date: dt.date | None = None, date_window: bool = True) -> ExtractionResult:
        data = Path(path).read_bytes()
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError(f"cannot decode image {path}")
        return self.extract(img, data, reference_date=reference_date, date_window=date_window)

    def extract(self, image_bgr: np.ndarray, image_bytes: bytes | None = None,
                reference_date: dt.date | None = None, date_window: bool = True,
                fallback_profile: object | None = None) -> ExtractionResult:
        """``reference_date``: the presentation date (default today); date reads must fall within the
        configured window around it (config readers.yaml date.window_months_before/after).
        ``date_window=False`` disables that plausibility window entirely (used for evaluation groups with
        arbitrary dates, see config/eval.yaml group_settings); ``reference_date`` is then ignored for reading."""
        import torch

        cuda = torch.cuda.is_available()
        if cuda:
            torch.cuda.reset_peak_memory_stats()
        t0 = time.perf_counter()
        if image_bytes is None:
            ok, buf = cv2.imencode(".png", image_bgr)
            image_bytes = buf.tobytes()
        input_sha = _sha(image_bytes)
        pp = self.cfg.get("preprocess", {})
        prepared = prepare_image(image_bgr, deskew=bool(pp.get("deskew", True)), max_side=pp.get("max_side"))
        t_prep = time.perf_counter()
        dets = self.detector.detect(prepared, fallback_profile) if fallback_profile is not None else self.detector.detect(prepared)
        self.last_detections = dets
        t_det = time.perf_counter()

        steps: dict[str, list[dict]] = {f: [{"step": "preprocess", "steps": prepared.steps}, self._det_step(d, input_sha)]
                                        for f, d in dets.items()}
        ls = self.cfg.get("line_split", {})

        # ---- handwriting batch: payee, figures, date line, words lines, date boxes
        hw_crops: list[np.ndarray] = []
        index: dict[str, list[int]] = {}

        def add(key: str, crop: np.ndarray) -> None:
            index.setdefault(key, []).append(len(hw_crops))
            hw_crops.append(crop)

        for f in ("payee", "amount_figures"):
            if f in dets and dets[f].crop.size:
                add(f, dets[f].crop)
        if "date" in dets and dets["date"].crop.size:
            add("date", remove_box_lines(dets["date"].crop))  # whole-line read without the box grid
            steps["date"].append({"step": "remove_box_lines", "method": "morphological open (long strokes) -> white"})
        if "amount_words" in dets and dets["amount_words"].crop.size:
            crop = dets["amount_words"].crop
            bands = split_lines(crop, ls.get("ink_row_frac", 0.02), ls.get("min_gap_rows", 4), ls.get("min_line_height_frac", 0.12),
                                valley=True)
            words_lines, how = line_images(crop, bands)
            for li in words_lines:
                add("amount_words", li)
            steps["amount_words"].append({"step": "line_split", "method": "horizontal_projection (+valley when lines touch)",
                                          "bands": bands, "line_images": how, **ls})
        date_cells: list[tuple[int, int, int, int]] = []
        box_crops: list[np.ndarray] = []
        if "date" in dets and dets["date"].crop.size:
            date_cells = find_date_boxes(dets["date"].crop)
            for x1, y1, x2, y2 in date_cells:
                mx, my = max(1, (x2 - x1) // 10), max(1, (y2 - y1) // 10)
                box_crops.append(dets["date"].crop[y1 + my:y2 - my, x1 + mx:x2 - mx])
            steps["date"].append({"step": "date_boxes", "found": len(date_cells), "cells": date_cells})
        if self.htr is None:
            hw_crops, index, box_crops = [], {}, []
        hw = self.htr.recognize_batch(hw_crops) if hw_crops else []
        cnn_opts: list[list[tuple[str, float]]] = []
        boxes_read: list = []
        if len(box_crops) == 8 and self.digits is not None:  # digit CNN per box (preferred)
            cnn_opts = self.digits.options(box_crops, top=3)
        elif len(box_crops) == 8 and self.htr:
            # single digits: separate short batch (a batch decodes until its longest sequence ends)
            boxes_read = self.htr.recognize_batch(box_crops, max_new_tokens=4)
        # ---- secondary reading paths (closed-vocabulary fields): constrained decoding, segmentation, pen-only.
        # Cascade: run for a field only when its PRIMARY read is not confident (see _secondary_for below).
        sec = self.cfg.get("secondary_paths", {"enabled": True})
        sec_on = bool(sec.get("enabled", True)) and self.htr is not None
        if sec_on and not _supports_constraint(self.htr):
            sec_on = False
            for f in ("payee", "amount_words", "amount_figures"):
                if f in steps:
                    steps[f].append({"step": "secondary_paths", "skipped": "recogniser does not support constrained decoding"})

        sec_ms = [0.0]

        def _secondary_for(field: str) -> list:
            t = time.perf_counter()
            try:
                return _secondary_paths(field)
            finally:
                sec_ms[0] += (time.perf_counter() - t) * 1000

        def _secondary_paths(field: str) -> list:
            if field == "payee":
                pc, pinfo = pen_only(dets["payee"].crop)
                steps["payee"].append({"step": "secondary_paths", "paths": ["pen_only+name_charset"], "pen_only": pinfo,
                                       "note": "character class only (letters, '.', spaces); no name list is used"})
                return _tag(self.htr.recognize_batch([pc], constraint="name")[0], "payee:pen_only+name_charset")
            if field == "amount_words":
                alts = _tag(combine_lines(self.htr.recognize_batch([remove_rules_and_tighten(li) for li in words_lines],
                                                                   constraint="words")), "words:clean+vocab_constrained")
                pcrop, pinfo = pen_only(dets["amount_words"].crop)
                if pinfo.get("applied"):
                    plines, _ = line_images(pcrop, split_lines(pcrop, valley=True))
                    alts += _tag(combine_lines(self.htr.recognize_batch(plines)), "words:pen_only")
                steps["amount_words"].append({"step": "secondary_paths", "paths": ["clean+vocab_constrained", "pen_only"],
                                              "pen_only": pinfo})
                return alts
            dimg, dinfo = digits_only_image(dets["amount_figures"].crop, steps["amount_figures"])
            if dimg is None:
                steps["amount_figures"].append({"step": "secondary_paths", "skipped": "no digit components found"})
                return []
            steps["amount_figures"].append({"step": "secondary_paths", "commas_seen": dinfo.get("n_commas", 0),
                                            "paths": ["digits_only", "digits_only+constrained"]})
            return (_tag(self.htr.recognize_batch([dimg])[0], "figures:digits_only")
                    + _tag(self.htr.recognize_batch([dimg], constraint="figures")[0], "figures:digits_only+constrained"))

        t_hw = time.perf_counter()

        # ---- printed batch
        pr_crops: list[np.ndarray] = []
        pindex: dict[str, list[int]] = {}
        for f in PRINTED:
            if f in dets and dets[f].crop.size:
                crop = dets[f].crop
                bands = split_lines(crop, ls.get("ink_row_frac", 0.02), ls.get("min_gap_rows", 4), ls.get("min_line_height_frac", 0.12)) \
                    if f == "bank_block" else [(0, crop.shape[0])]
                for y0, y1 in bands:
                    pindex.setdefault(f, []).append(len(pr_crops))
                    pr_crops.append(crop[y0:y1])
                if f == "bank_block":
                    steps[f].append({"step": "line_split", "bands": bands})
        if self.printed is None:
            pr_crops, pindex = [], {}
        pr = self.printed.recognize_batch(pr_crops) if pr_crops else []
        t_pr = time.perf_counter()

        th = self.thresholds
        hmid = [self.htr.model_ref] if self.htr else []
        pmid = [self.printed.model_ref] if self.printed else []
        out: dict[str, ReadResult] = {}
        if "payee" in index:
            out["payee"] = read_payee(hw[index["payee"][0]], th, hmid, steps["payee"])
            if sec_on and out["payee"].state != "confident":
                out["payee"] = merge_alternatives(out["payee"], _secondary_for("payee"), _payee_value, ["payee:pen_only+name_charset"],
                                                 supply_value=False)  # candidates only: did not generalise (writer 2, synthetic)
        if "amount_figures" in index:
            out["amount_figures"] = read_amount_figures(hw[index["amount_figures"][0]], th, hmid, steps["amount_figures"])
            if sec_on and out["amount_figures"].state != "confident":
                out["amount_figures"] = merge_alternatives(out["amount_figures"], _secondary_for("amount_figures"), _figures_value,
                                                           ["figures:digits_only", "figures:digits_only+constrained"])
        if "amount_words" in index:
            cands = combine_lines([hw[i] for i in index["amount_words"]])
            out["amount_words"] = read_amount_words(cands, th, hmid, self.cfg.get("amount_words", {}).get("max_edit_distance"),
                                                    steps["amount_words"])
            if sec_on and out["amount_words"].state != "confident":
                out["amount_words"] = merge_alternatives(out["amount_words"], _secondary_for("amount_words"), _words_value,
                                                         ["words:clean+vocab_constrained", "words:pen_only"])
        if "date" in index:
            dcfg = self.cfg.get("date", {})
            window = date_window_for(dcfg, reference_date, date_window)
            if window is None:  # (an enabled window is recorded by read_date as step "date.window")
                steps["date"].append({"step": "date.window", "enabled": False, "reason": "disabled for this evaluation group"})
            y0, y1 = dcfg.get("year_min", 2000), dcfg.get("year_max", 2099)
            box_cands = None
            if cnn_opts:
                box_cands = combine_box_digits(cnn_opts, y0, y1, scoring="product", window=window, source="digit_cnn") or None
                steps["date"].append({"step": "digit_cnn", "model": self.digits.model_ref if self.digits else None,  # type: ignore[union-attr]
                                      "per_box_top3": cnn_opts, "sequence_score": "product of digit probabilities"})
            elif len(boxes_read) == 8:
                box_cands = combine_box_digits([digit_options(c) for c in boxes_read], y0, y1, window=window) or None
            out["date"] = read_date(box_cands, hw[index["date"][0]], th,
                                    hmid + ([str(self.digits.model_ref.get("model_id"))] if cnn_opts and self.digits else []),
                                    steps["date"], y0, y1, window=window, prefer_boxes=bool(cnn_opts))
        if "ifsc" in pindex:
            out["ifsc"] = read_ifsc(pr[pindex["ifsc"][0]], th, self.cfg.get("ifsc", {}).get("master_csv"), pmid, steps["ifsc"])
        if "account_number" in pindex:
            out["account_number"] = read_account_number(pr[pindex["account_number"][0]], th, pmid, steps["account_number"],
                                                        int(self.cfg.get("account_number", {}).get("max_repeat_run_for_confident", 3)))
        if "bank_block" in pindex:
            out["bank_block"] = read_bank_block(combine_lines([pr[i] for i in pindex["bank_block"]]), th, pmid, steps["bank_block"])
        if "micr_line" in dets and dets["micr_line"].crop.size and self.micr is not None:
            out["micr_line"] = self.micr.read(dets["micr_line"].crop, th, steps["micr_line"])
        unavailable = {f: name for name, comp, fs in (("htr", self.htr, HANDWRITTEN), ("printed", self.printed, PRINTED),
                                                      ("micr", self.micr, ("micr_line",))) if comp is None for f in fs}
        for f, comp_name in unavailable.items():
            out[f] = ReadResult(field=f, state="unsupported", provenance=steps.get(f, []),
                                reasons=[f"component_unavailable: {comp_name} reader not loaded"])
        t_micr = time.perf_counter()
        if "signature" in dets:
            out["signature"] = ReadResult(field="signature", state="unsupported", provenance=steps["signature"],
                                          reasons=["signature region located; it is assessed by the signature check, not read as text"])

        for f in (*HANDWRITTEN, *PRINTED, "micr_line", "signature"):
            if f not in out:
                out[f] = not_detected(f, "no detector box and no usable template region" if f not in dets else "empty crop")
                continue
            r = out[f]
            if f in dets and dets[f].source == "template_fallback":
                r.reasons.append("crop came from TEMPLATE FALLBACK (no detector evidence): capped at uncertain")
                if r.state == "confident":
                    r.state = "uncertain"
            out[f] = maybe_cascade(r, dets[f].crop if f in dets else None, self.cfg, self.second)
        # words<->figures agreement selects a shared value for non-confident fields (no promotion), then the
        # calibrated corroboration rule. Both run AFTER the template-fallback cap.
        if out["amount_words"].state != "not_detected" and out["amount_figures"].state != "not_detected":
            out["amount_words"], out["amount_figures"] = agree_words_figures(out["amount_words"], out["amount_figures"])
        # cross-field corroboration AFTER the template-fallback cap, so a capped words read can never corroborate
        out["amount_figures"] = corroborate_amount_figures(
            out["amount_words"], out["amount_figures"],
            figures_from_template=("amount_figures" in dets and dets["amount_figures"].source == "template_fallback"))
        t_end = time.perf_counter()
        return ExtractionResult(
            input_sha256=input_sha, image_size=(image_bgr.shape[1], image_bgr.shape[0]), preprocessing=prepared.steps,
            fields=out,
            detections={f: {"source": d.source, "confidence": d.confidence, "box": list(d.box),
                            "box_in_original": list(d.box_in_original), "crop_sha256": d.crop_sha256}
                        for f, d in dets.items()},
            timings_ms={"preprocess": round((t_prep - t0) * 1000, 1), "detect": round((t_det - t_prep) * 1000, 1),
                        "handwriting": round((t_hw - t_det) * 1000, 1), "printed": round((t_pr - t_hw) * 1000, 1),
                        "micr": round((t_micr - t_pr) * 1000, 1),
                        "secondary_paths": round(sec_ms[0], 1), "total": round((t_end - t0) * 1000, 1)},
            vram_peak_mb=round(torch.cuda.max_memory_allocated() / 2**20, 1) if cuda else None,
            versions={"readers_config": self.cfg["version"], "thresholds": th.version,
                      "profile": getattr(fallback_profile, "version", None) or self.detector.profile.version},
        )
