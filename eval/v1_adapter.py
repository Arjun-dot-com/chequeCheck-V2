"""Run the V1 pipeline (YOLO ROI + TrOCR) on a GT split and emit V2 preds.jsonl.

    python -m eval.v1_adapter --gt data/synth/v1/test/gt.jsonl --out reports/v1_baseline/preds.jsonl \
        --report-dir reports/v1_baseline

V1 code is used unmodified (cv_core.preprocessor / roi_extractor / ocr_engine).
The SNN fraud checker is skipped: its weights are not in the repo, and signature
verification is not scored in Phase 1.

Confidence policy (no fake confidence):
* V1 reports ``confidence: 100.0`` for every OCR result. That is a constant, not
  a model score, so ``confidence`` is left ``None`` and ``calibrated=False``.
* ``--state-policy as_reported`` (default) marks every non-empty V1 output
  ``confident``, because that is how V1 presents it to users; this is what
  makes V1's *silent-error rate* measurable. ``--state-policy uncertain``
  marks them ``uncertain`` instead.
* Fields V1 has no class for (ifsc, amount_words, micr_line) are ``not_detected``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import time
from pathlib import Path
from typing import Literal

import cv2
import numpy as np

from synth.numwords import parse_figures_paise
from synth.schema import ChequeGT

from .schema import Candidate, ChequePrediction, FieldPrediction, ModelRef, Provenance

LOGGER = logging.getLogger("eval.v1_adapter")

# V1 YOLO class -> V2 field name
V1_TO_V2: dict[str, str] = {
    "IssueBank": "bank_block",
    "ReceiverName": "payee",
    "AcNo": "account_number",
    "Amt": "amount_figures",
    "ChqNo": "cheque_number",  # V1 reads the printed cheque no.; V2 scores it as normalised cheque_number
    "DateIss": "date",
    "Sign": "signature",
}
V1_UNSUPPORTED: tuple[str, ...] = ("ifsc", "amount_words", "micr_line")
V1_CONF_THRESHOLD = 0.3  # identical to V1 cv_core.roi_extractor
# V1 YOLO class order (V1 dataset.yaml). Kept here because cv_core.roi_extractor is now the V2 detector.
V1_CLASS_NAMES: tuple[str, ...] = ("IssueBank", "ReceiverName", "AcNo", "Amt", "ChqNo", "DateIss", "Sign")


class _V1Roi:
    """V1's ROI model exactly as V1 used it (plain ultralytics YOLO on the original image)."""

    def __init__(self, weights: str) -> None:
        from ultralytics import YOLO

        self.model = YOLO(weights)
        self.class_names = list(V1_CLASS_NAMES)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def normalise_v1_field(field: str, text: str) -> tuple[dict[str, str | int | None], list[str]]:
    """Light, documented normalisation of V1 raw text into V2 normalised values."""
    steps: list[str] = []
    norm: dict[str, str | int | None] = {}
    if field == "amount_figures":
        paise = parse_figures_paise(text)
        steps.append(f"parse_figures_paise -> {paise}")
        norm["amount_paise"] = paise
    elif field == "date":
        digits = re.sub(r"\D", "", text)
        steps.append(f"digits_only -> {digits!r}")
        iso = None
        if len(digits) == 8:
            try:
                iso = time.strftime("%Y-%m-%d", time.strptime(digits, "%d%m%Y"))
            except ValueError:
                iso = None
        steps.append(f"strptime(%d%m%Y) -> {iso}")
        norm["date_iso"] = iso
    elif field == "cheque_number":
        digits = re.sub(r"\D", "", text)
        steps.append(f"digits_only -> {digits!r}")
        norm["cheque_number"] = digits if len(digits) == 6 else None
        steps.append("require 6 digits")
    elif field == "account_number":
        digits = re.sub(r"\D", "", text)
        steps.append(f"digits_only -> {digits!r}")
        norm["account_number"] = digits or None
    return norm, steps


class V1Runner:
    def __init__(self, weights: Path, trocr: str, device: str | None) -> None:
        from cv_core.ocr_engine import OCREngine  # V1, unmodified
        from cv_core.preprocessor import ChequePreprocessor

        self.preprocessor = ChequePreprocessor()
        self.roi = _V1Roi(str(weights))
        self.ocr = OCREngine(model_name=trocr, device=device)
        self.detector_ref = ModelRef(model_id="v1-yolo-cheque_roi_extractor", version="v1", sha256=sha256_file(weights))
        self.recogniser_ref = ModelRef(model_id=trocr, version=self._hf_revision(trocr), sha256=self._hf_weights_sha(trocr))
        LOGGER.info("V1 loaded: device=%s yolo=%s trocr=%s", self.ocr.device, self.detector_ref.sha256[:12], trocr)

    @staticmethod
    def _hf_file(repo: str) -> Path | None:
        try:
            from huggingface_hub import try_to_load_from_cache
        except ImportError:
            return None
        for name in ("model.safetensors", "pytorch_model.bin"):
            p = try_to_load_from_cache(repo, name)
            if isinstance(p, str):
                return Path(p)
        return None

    def _hf_revision(self, repo: str) -> str | None:
        p = self._hf_file(repo)
        return p.parent.name if p else None  # snapshot commit hash

    def _hf_weights_sha(self, repo: str) -> str | None:
        p = self._hf_file(repo)
        return sha256_file(p) if p else None

    def detect(self, image: np.ndarray) -> dict[str, tuple[list[float], float]]:
        """Same selection semantics as V1 ROIExtractor.extract_all (later boxes overwrite earlier)."""
        results = self.roi.model(image, verbose=False)[0]
        found: dict[str, tuple[list[float], float]] = {}
        for box in results.boxes:
            cls_id = int(box.cls[0].item())
            conf = float(box.conf[0].item())
            if conf > V1_CONF_THRESHOLD:
                x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
                if x2 <= x1 or y2 <= y1:
                    continue
                found[self.roi.class_names[cls_id]] = ([x1, y1, x2, y2], conf)
        return found

    def oracle_detect(self, gt: ChequeGT) -> dict[str, tuple[list[float], float]]:
        """DIAGNOSTIC ONLY: use GT boxes for V1's classes (isolates TrOCR from the detector)."""
        inv = {v2: v1 for v1, v2 in V1_TO_V2.items()}
        out: dict[str, tuple[list[float], float]] = {}
        for field, boxes in gt.boxes.items():
            if field in inv and boxes:
                x1, y1, x2, y2 = boxes[0]
                out[inv[field]] = ([int(x1), int(y1), int(round(x2)), int(round(y2))], 1.0)
        return out

    def predict(self, image_path: Path, image_id: str, policy: str, store_dir: Path | None,
                oracle_gt: ChequeGT | None = None) -> ChequePrediction:
        img_bytes = image_path.read_bytes()
        img_sha = sha256_bytes(img_bytes)
        _clean, image = self.preprocessor.preprocess(str(image_path))
        prep = [
            {"step": "cv2.imread", "params": {"flags": "IMREAD_COLOR"}},
            {"step": "v1_preprocess(gray,gauss5,otsu,deskew)", "params": {"used_for_detection": False}},
        ]
        fields: dict[str, FieldPrediction] = {}
        for f in V1_UNSUPPORTED:
            fields[f] = FieldPrediction(state="not_detected", provenance=Provenance(
                input_image_sha256=img_sha, notes=["V1 has no detector class / recogniser for this field"]))
        dets = self.oracle_detect(oracle_gt) if oracle_gt is not None else self.detect(image)
        detector_ref = (ModelRef(model_id="ORACLE-GT-BOXES (diagnostic, not a pipeline)") if oracle_gt is not None
                        else self.detector_ref)
        for v1_cls, v2_field in V1_TO_V2.items():
            if v1_cls not in dets:
                fields[v2_field] = FieldPrediction(state="not_detected", provenance=Provenance(
                    input_image_sha256=img_sha, preprocessing=prep, detector=detector_ref,
                    notes=[f"no {v1_cls} box (V1 YOLO threshold {V1_CONF_THRESHOLD}, or no GT box in oracle mode)"]))
                continue
            (x1, y1, x2, y2), det_conf = dets[v1_cls]
            crop = image[y1:y2, x1:x2]
            ok, png = cv2.imencode(".png", crop)
            crop_sha = sha256_bytes(png.tobytes()) if ok else None
            if store_dir is not None and crop_sha:
                store_dir.mkdir(parents=True, exist_ok=True)
                (store_dir / f"{crop_sha}.png").write_bytes(png.tobytes())
            prov = Provenance(
                input_image_sha256=img_sha, preprocessing=prep, crop_box=[x1, y1, x2, y2], crop_sha256=crop_sha,
                detector=detector_ref, detector_score=None if oracle_gt is not None else round(det_conf, 5),
                notes=["V1 OCR confidence is a constant 100.0, not a model score -> confidence=None"],
            )
            if v2_field == "signature":
                fields[v2_field] = FieldPrediction(state="uncertain", provenance=prov.model_copy(update={
                    "notes": prov.notes + ["signature box detected only; SNN verification not run in Phase 1"]}))
                continue
            raw = self.ocr._recognize(crop)  # V1's own greedy TrOCR decode
            norm, steps = normalise_v1_field(v2_field, raw)
            prov = prov.model_copy(update={"recogniser": self.recogniser_ref, "raw_output": raw,
                                           "top_k": [Candidate(text=raw, score=None)], "normalisation": steps})
            if not raw:
                fields[v2_field] = FieldPrediction(state="not_detected", provenance=prov)
                continue
            state: Literal["confident", "uncertain"] = "confident" if policy == "as_reported" else "uncertain"
            fields[v2_field] = FieldPrediction(state=state, value=raw, normalised=norm, confidence=None,
                                               calibrated=False, provenance=prov)
        name = "v1-trocr-oracle-boxes" if oracle_gt is not None else "v1-baseline"
        return ChequePrediction(image_id=image_id, pipeline=name, pipeline_version="v1@081a813", fields=fields)


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gt", default="data/synth/v1/test/gt.jsonl")
    ap.add_argument("--out", default="reports/v1_baseline/preds.jsonl")
    ap.add_argument("--weights", default="cv_core/models/cheque_roi_extractor/weights/best.pt")
    ap.add_argument("--trocr", default="microsoft/trocr-base-handwritten")
    ap.add_argument("--device", default=None, help="cuda / cpu (default: auto)")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--state-policy", choices=["as_reported", "uncertain"], default="as_reported")
    ap.add_argument("--store-dir", default="data/store", help="crop store (data/store/<sha256>.png); 'none' disables")
    ap.add_argument("--report-dir", default=None, help="if set, run eval.run_eval into this dir afterwards")
    ap.add_argument("--oracle-boxes", action="store_true",
                    help="DIAGNOSTIC: replace V1 YOLO with GT boxes to measure V1 TrOCR alone")
    args = ap.parse_args(argv)

    gt_path = Path(args.gt)
    with open(gt_path, encoding="utf-8") as fh:
        gts = [ChequeGT.model_validate_json(l) for l in fh if l.strip()]
    if args.limit:
        gts = gts[: args.limit]
    weights = Path(args.weights)
    if not weights.is_file():
        raise SystemExit(f"V1 YOLO weights not found: {weights} (copy chequeCheck/cv_core/models/cheque_roi_extractor/weights/best.pt)")
    runner = V1Runner(weights, args.trocr, args.device)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    store = Path(args.store_dir) if args.store_dir and args.store_dir.lower() != "none" else None
    t0 = time.time()
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        for i, gt in enumerate(gts):
            try:
                pred = runner.predict(gt_path.parent / gt.image_path, gt.image_id, args.state_policy, store,
                                      oracle_gt=gt if args.oracle_boxes else None)
            except Exception as exc:  # keep going; record the failure honestly
                LOGGER.exception("V1 failed on %s", gt.image_id)
                pred = ChequePrediction(image_id=gt.image_id, pipeline="v1-baseline", fields={}, errors=[repr(exc)])
            fh.write(pred.model_dump_json() + "\n")
            if (i + 1) % 10 == 0 or i + 1 == len(gts):
                el = time.time() - t0
                LOGGER.info("%d/%d done (%.1fs/img)", i + 1, len(gts), el / (i + 1))
    if args.report_dir:
        from .run_eval import run

        n_note = f"V1 run on {len(gts)} images from {gt_path}" + (f" (--limit {args.limit})" if args.limit else "")
        oracle_note = ("DIAGNOSTIC: GT boxes replaced V1 YOLO (oracle). This is NOT an achievable pipeline result; "
                       "it isolates V1 TrOCR quality.") if args.oracle_boxes else "Faithful V1: V1 YOLO detector + V1 TrOCR."
        run(out, [gt_path], Path(args.report_dir), Path("config/eval.yaml"),
            name="v1_trocr_oracle_boxes" if args.oracle_boxes else "v1_baseline", notes=[
            oracle_note,
            n_note,
            f"state policy: {args.state_policy} (V1 shows every OCR output with confidence 100.0; that constant is NOT used as a confidence)",
            "V1 has no ifsc / amount_words / micr_line outputs -> not_detected. V1 ChqNo crop scored as normalised cheque_number.",
            f"device: {runner.ocr.device}; YOLO weights sha256 {runner.detector_ref.sha256}",
        ])
        print(f"report: {Path(args.report_dir) / 'report.md'}")


if __name__ == "__main__":
    main()
