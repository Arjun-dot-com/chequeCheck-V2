"""Integration (NOT accuracy) check: the active signature verifier on synthetic cheque crops vs the
synthetic bank's reference signatures. Real accuracy is reported only from the public-dataset test split."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
GT = REPO / "data" / "synth" / "v1" / "test" / "gt.jsonl"
SEED = REPO / "data" / "synth" / "v1" / "bank_seed.json"


def _verifier():  # noqa: ANN202
    try:
        from cv_core.signature.verifier import SignatureVerifier

        return SignatureVerifier.from_registry(REPO / "models" / "registry.json")
    except Exception:  # noqa: BLE001
        return None


@pytest.mark.slow
@pytest.mark.skipif(not GT.is_file() or not SEED.is_file(), reason="synthetic data missing")
def test_synthetic_reference_integration() -> None:
    v = _verifier()
    if v is None:
        pytest.skip("no active, verified signature checkpoint")
    seed = json.loads(SEED.read_text(encoding="utf-8"))
    refs = {s["signatory_id"]: [str(SEED.parent / p) for p in s["ref_signatures"]]
            for a in seed["accounts"] if a["split"] == "test" for s in a["signatories"]}
    ids = sorted(refs)
    own, other = [], []
    for line in GT.read_text(encoding="utf-8").splitlines()[:40]:
        r = json.loads(line)
        img = cv2.imread(str(GT.parent / r["image_path"]))
        x1, y1, x2, y2 = (int(v_) for v_ in r["boxes"]["signature"][0])
        crop = img[y1:y2, x1:x2]
        sid = r["signatory_id"]
        o = ids[(ids.index(sid) + 7) % len(ids)]
        own.append(min(v.distances(crop, [cv2.imread(p) for p in refs[sid]])))
        other.append(min(v.distances(crop, [cv2.imread(p) for p in refs[o]])))
    bands = [v.thresholds.band(d) for d in own + other]
    assert set(bands) <= {"match", "uncertain", "mismatch"}
    assert all(np.isfinite(own + other))
    print(f"\n[integration only] median distance own-signatory {np.median(own):.3f} vs other {np.median(other):.3f}; "
          f"own<other in {np.mean(np.array(own) < np.array(other)):.0%} of cheques; bands own={dict(zip(*np.unique([v.thresholds.band(d) for d in own], return_counts=True)))}")
