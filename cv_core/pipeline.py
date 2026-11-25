"""Legacy /scan adapter over the V2 extraction stage.

The V1 response shape (status / extracted_data / validation) is kept so the
existing frontend keeps working, but:
* confidences are model scores (percent of the reader's 0–1 score) or ``null`` —
  never a hard-coded value;
* every field also carries its ``state`` and ``calibration``;
* validation flags are ``null`` unless the check actually ran, with the reason in
  ``validation.checks`` (outcome pass | fail_unverified | not_checked) — a check
  that did not run is never reported as ``false``/clean.
"""

from __future__ import annotations

import logging
from pathlib import Path

import cv2
import numpy as np

from .extraction import ChequeExtractor, ExtractionResult
from .preprocessor import ChequePreprocessor

LOGGER = logging.getLogger(__name__)

# legacy API field -> (V2 field, how to get the value)
EXTRACTED_FIELDS: tuple[str, ...] = ("micr_code", "date", "payee", "amount", "cheque_number", "bank_name")


def _pct(conf: float | None) -> float | None:
    return None if conf is None else round(conf * 100, 1)


class ChequeProcessingPipeline:
    """Builds the V2 extractor once; optional calibrated signature verifier for the legacy signature check.

    The V1 amount-image comparison is gone (Phase 5): amounts are checked by EX-01 / AC-05.
    """

    def __init__(
        self,
        registry_path: str | Path | None = None,
        extractor: ChequeExtractor | None = None,
        signature_verifier: object | None = None,
    ) -> None:
        self.preprocessor = ChequePreprocessor()
        self.extractor = extractor or ChequeExtractor(registry=registry_path or "models/registry.json")
        self.signature_verifier = signature_verifier
        self.fraud_unavailable_reason: str | None = None if signature_verifier is not None else \
            "component_unavailable: signature verifier not loaded"

    @staticmethod
    def _load_reference(reference_path: str | None) -> np.ndarray | None:
        if reference_path is None:
            return None
        path = Path(reference_path)
        if not path.is_file():
            return None
        return cv2.imread(str(path), cv2.IMREAD_COLOR)

    @staticmethod
    def legacy_fields(res: ExtractionResult) -> dict[str, dict[str, object]]:
        f = res.fields

        def item(name: str, value: object) -> dict[str, object]:
            r = f[name]
            usable = r.state in ("confident", "uncertain")
            return {"value": "" if value is None or not usable else str(value), "confidence": _pct(r.confidence) if usable else None,
                    "state": r.state, "calibration": r.calibration}

        micr = f["micr_line"].value_normalised if isinstance(f["micr_line"].value_normalised, dict) else {}
        amount = item("amount_figures", f["amount_figures"].raw_text)
        amount["amount_paise"] = f["amount_figures"].value_normalised if isinstance(f["amount_figures"].value_normalised, int) else None
        return {
            "micr_code": item("micr_line", micr.get("micr_code")) | {"note": "optical read; magnetic ink not verified"},
            "date": item("date", f["date"].value_normalised),
            "payee": item("payee", f["payee"].raw_text),
            "amount": amount,
            "cheque_number": item("micr_line", micr.get("cheque_number")) | {"note": "from optical MICR read"},
            "bank_name": item("bank_block", f["bank_block"].raw_text),
        }

    def process_cheque(
        self,
        image_path: str,
        reference_signature_path: str | None = None,
        reference_amount_path: str | None = None,
    ) -> dict[str, object]:
        if not Path(image_path).is_file():
            raise FileNotFoundError(f"Cheque image not found: {image_path}")
        image = self.preprocessor.load_image(image_path)  # handles PDFs
        res = self.extractor.extract(image, Path(image_path).read_bytes())
        # crops for the legacy SNN comparisons: the same detections (same prepared geometry) the reads used
        dets = self.extractor.last_detections

        checks: list[dict[str, object]] = []
        is_signed: bool | None = None
        amount_tamper_flag: bool | None = None

        def not_checked(name: str, requirement: str, reason: str) -> None:
            checks.append({"name": name, "outcome": "not_checked", "reason": reason, "requirement": requirement})

        ref_sig = self._load_reference(reference_signature_path)
        sig = dets.get("signature")
        v = self.signature_verifier
        if v is None:
            not_checked("signature_match", "required", self.fraud_unavailable_reason or "component_unavailable")
        elif ref_sig is None:
            not_checked("signature_match", "required", "missing_reference: no reference signature supplied")
        elif sig is None or sig.source != "detector":
            not_checked("signature_match", "required", "signature region not detected")
        else:
            d = v.distances(sig.crop, [ref_sig])[0]  # type: ignore[attr-defined]
            band = v.thresholds.band(d)  # type: ignore[attr-defined]
            outcome = {"match": "pass", "mismatch": "fail_verified", "uncertain": "fail_unverified"}[band]
            is_signed = None if band == "uncertain" else band == "match"
            checks.append({"name": "signature_match", "outcome": outcome, "requirement": "required", "distance": round(d, 4),
                           "band": band, "calibration": v.thresholds.calibration})  # type: ignore[attr-defined]
        # amount_tamper_flag: the V1 amount-image SNN comparison was removed; amount consistency = EX-01 / AC-05
        checks.append({"name": "amount_visual_match", "outcome": "not_applicable", "requirement": "optional",
                       "reason": "removed in V2: amount consistency is checked by EX-01 (words == figures) and AC-05"})
        not_checked("payee_match", "optional", "no reference payee in this API")

        return {
            "status": "success",
            "extracted_data": self.legacy_fields(res),
            "validation": {
                "is_signed": is_signed,
                "amount_tamper_flag": amount_tamper_flag,
                "payee_tamper_flag": None,
                "checks": checks,
            },
            "input_sha256": res.input_sha256,
        }
