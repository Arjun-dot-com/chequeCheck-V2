"""Model/service components with per-component readiness. A missing component degrades only its checks."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from pydantic import BaseModel

from core.bank_client import BankClient
from cv_core.extraction import ChequeExtractor
from cv_core.field_detector import FieldDetector
from cv_core.readers.base import load_readers_config

LOGGER = logging.getLogger(__name__)


class ComponentStatus(BaseModel):
    ready: bool
    detail: str


def load_signature_component(registry: str | Path, st: dict[str, ComponentStatus],
                             thresholds_path: str | Path | None = None) -> object | None:
    """Signature is 'ready' ONLY if an active, sha256-verified checkpoint AND calibrated thresholds load."""
    from cv_core.model_registry import ModelIntegrityError
    from cv_core.signature.verifier import SignatureVerifier

    try:
        v = SignatureVerifier.from_registry(registry, thresholds_path)
        st["signature"] = ComponentStatus(ready=True, detail=f"{v.model_ref.get('model_id')} sha256 verified; "
                                                             f"t_low={v.thresholds.t_low} t_high={v.thresholds.t_high} ({v.thresholds.calibration})")
        return v
    except ModelIntegrityError as exc:
        LOGGER.error("signature checkpoint failed verification: %s", exc)
        st["signature"] = ComponentStatus(ready=False, detail="unavailable: checkpoint failed sha256 verification")
    except (FileNotFoundError, ValueError) as exc:
        LOGGER.warning("signature verifier unavailable: %s", exc)  # detail (may contain paths) only in the server log
        st["signature"] = ComponentStatus(ready=False, detail=f"unavailable: {type(exc).__name__}")
    except Exception as exc:  # noqa: BLE001
        LOGGER.exception("signature verifier failed to load")
        st["signature"] = ComponentStatus(ready=False, detail=f"unavailable: {type(exc).__name__}")
    return None


class Components:
    def __init__(self, extractor: ChequeExtractor, bank: BankClient | None, status: dict[str, ComponentStatus],
                 signature: object | None = None, format_identifier: object | None = None) -> None:
        self.extractor = extractor
        self.bank = bank
        self.status = status
        self.signature = signature  # SignatureVerifier or None
        self.format_identifier = format_identifier  # FormatIdentifier or None (Phase 3; optional)

    @classmethod
    def load(cls, registry: str | Path = "models/registry.json", bank_url: str | None = None,
             bank_timeout_s: float = 2.0) -> "Components":
        from cv_core.readers.htr import TrOCREngine
        from cv_core.readers.micr import MicrReader

        cfg = load_readers_config()
        dev = cfg.get("device", "auto")
        st: dict[str, ComponentStatus] = {}

        def attempt(name: str, fn):  # noqa: ANN001, ANN202
            try:
                obj = fn()
                st[name] = ComponentStatus(ready=True, detail=getattr(obj, "model_ref", None) and str(obj.model_ref) or "loaded")
                return obj
            except Exception as exc:  # noqa: BLE001 - a missing component degrades only its checks
                LOGGER.exception("component %s unavailable", name)
                st[name] = ComponentStatus(ready=False, detail=f"unavailable: {type(exc).__name__}")
                return None

        h, p, m = cfg["htr"], cfg["printed"], cfg["micr"]
        detector = attempt("detector", lambda: FieldDetector.from_registry(registry, device=None if dev == "auto" else dev))
        if detector is not None:
            st["detector"].detail = str(detector.backend.model_ref)  # type: ignore[union-attr]
        htr = attempt("htr", lambda: TrOCREngine(h["model_id"], dev, cfg.get("fp16", True), h["num_beams"],
                                                 h["num_return_sequences"], h["max_new_tokens"], h.get("length_penalty", 1.0)))
        printed = attempt("printed", lambda: TrOCREngine(p["model_id"], dev, cfg.get("fp16", True), p["num_beams"],
                                                         p["num_return_sequences"], p["max_new_tokens"], p.get("length_penalty", 1.0)))
        micr = attempt("micr", lambda: MicrReader(m["font_path"], m["transit_char"], m["on_us_char"], m["amount_char"], m["dash_char"]))
        if micr is not None:
            st["micr"].detail = f"{micr.model_id} (optical read only)"
        signature = load_signature_component(registry, st)
        from cv_core.readers.digits import DigitRecognizer

        digits = attempt("digits", lambda: DigitRecognizer.from_registry(registry))  # optional: TrOCR per-box fallback
        if digits is not None:
            st["digits"].detail = f"{digits.model_ref.get('model_id')} sha256 verified"
        else:
            st["digits"].detail += " (date boxes fall back to TrOCR)"
        from cv_core.formats.identify import FormatIdentifier

        fmt = attempt("format_identifier", lambda: FormatIdentifier.from_registry(registry))  # optional: unknown -> not_checked
        if fmt is not None:
            st["format_identifier"].detail = f"{fmt.index.version} sha256 verified ({len(fmt.index.layouts)} reference leaves)"
        # field crops live next to the images and the database (CHEQUECHECK_DATA_DIR), so they survive restarts when
        # the data directory is persistent (Phase 10; previously always ./data/store)
        crop_store = Path(os.environ.get("CHEQUECHECK_DATA_DIR") or "data") / "store"
        extractor = ChequeExtractor(detector=detector, htr=htr, printed=printed, micr=micr, build_missing=False, digits=digits,
                                    store_dir=crop_store)
        url = bank_url or os.environ.get("MOCK_BANK_URL")
        bank = BankClient(url, bank_timeout_s) if url else None
        return cls(extractor, bank, st, signature, fmt)

    def health(self) -> dict[str, dict]:
        out = {k: v.model_dump() for k, v in self.status.items()}
        if self.bank is None:
            out["mock_bank"] = {"ready": False, "detail": "not configured"}
        else:
            ok, detail = self.bank.ping()
            out["mock_bank"] = {"ready": ok, "detail": detail}
        return out

    def versions(self) -> dict[str, str | None]:
        ex = self.extractor
        det_ref = getattr(ex.detector.backend, "model_ref", None) if ex.detector else None
        return {
            "readers_config": ex.cfg["version"], "thresholds": ex.thresholds.version,
            "profile": ex.detector.profile.version if ex.detector else None,
            "detector": f"{det_ref.get('model_id')}@{str(det_ref.get('sha256'))[:12]}" if isinstance(det_ref, dict) else None,
            "htr": getattr(ex.htr, "model_ref", None), "printed": getattr(ex.printed, "model_ref", None),
            "micr": getattr(ex.micr, "model_id", None),
        }
