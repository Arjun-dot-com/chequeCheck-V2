"""Signature evidence for SG-01: compare the cheque's signature crop with the bank's references.

Per signatory: best (minimum) distance over that signatory's reference images -> band.
Account signing rule: ``required_signatories`` = number of signatories whose signature must pass
(1 = any one; n = jointly). With one signature region on the cheque, "jointly" requires every
listed signatory's references to match the region (documented limitation: no multi-signature split).
"""

from __future__ import annotations

import logging

import cv2
import numpy as np

LOGGER = logging.getLogger(__name__)


def signature_evidence(verifier, crop: np.ndarray | None, account_no: str | None, bank, source: str | None) -> dict:  # noqa: ANN001
    """Return a dict consumed by SG-01: {status, band, per_signatory, ...}.

    status: ok | missing_reference | component_unavailable | no_crop
    """
    base = {"verifier": getattr(verifier, "model_ref", None)}
    if verifier is None:
        return {**base, "status": "component_unavailable", "reason": "signature verifier not loaded"}
    if crop is None or crop.size == 0:
        return {**base, "status": "no_crop", "reason": "no signature region on the cheque"}
    if account_no is None:
        return {**base, "status": "missing_reference", "reason": "account number not read; cannot fetch references"}
    if bank is None:
        return {**base, "status": "component_unavailable", "reason": "mock bank not configured"}
    acc = bank.account(account_no)
    sigs = bank.signatures(account_no)
    if not acc.available or not sigs.available:
        return {**base, "status": "component_unavailable", "reason": acc.reason or sigs.reason or "bank unavailable"}
    if not acc.found:
        return {**base, "status": "missing_reference", "reason": "account not found"}
    items = sigs.data.get("items", []) if isinstance(sigs.data, dict) else []
    by_sig: dict[str, list[np.ndarray]] = {}
    for it in items:
        raw = bank.signature_image(it["id"])
        img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_GRAYSCALE) if raw else None
        if img is not None:
            by_sig.setdefault(it["signatory_id"], []).append(img)
    if not by_sig:
        return {**base, "status": "missing_reference", "reason": "no reference signatures on file"}
    th = verifier.thresholds
    per = {}
    for sid, refs in by_sig.items():
        d = verifier.distances(crop, refs)
        best = min(d)
        per[sid] = {"min_distance": round(best, 4), "n_refs": len(refs), "band": th.band(best)}
    required = max(1, int(acc.data.get("required_signatories", 1)))
    ranked = sorted(per.values(), key=lambda v: v["min_distance"])
    considered = ranked[:required] if required < len(ranked) else ranked
    order = {"match": 0, "uncertain": 1, "mismatch": 2}
    band = max((v["band"] for v in considered), key=lambda b: order[b])  # every required signatory must pass
    if len(per) < required:
        band = "uncertain" if band == "match" else band
    return {**base, "status": "ok", "band": band, "per_signatory": per, "required_signatories": required,
            "t_low": th.t_low, "t_high": th.t_high, "calibration": th.calibration, "crop_source": source}
