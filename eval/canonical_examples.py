"""Example canonical records (Phase 4): one CTS-2010 synthetic cheque and one IDRBT cheque, same schema.

    python -m eval.canonical_examples

Runs the REAL extractor (format identification -> per-format fallback profile -> readers), builds the canonical
record with core.canonical.build, verifies provenance (image + crop hashes on disk), and writes
docs/examples/canonical_{cts2010_synthetic,idrbt}.json. The IDRBT example comes from a real cheque, so the account
number and payee are masked in the written file (the in-memory record and the API keep the real values).
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import cv2

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "docs" / "examples"
STORE = REPO / "data" / "store"  # same content-addressed store the app uses (git-ignored)
EXAMPLES = {
    "cts2010_synthetic": REPO / "data" / "synth" / "v1" / "test" / "images" / "test_00150.jpg",
    "idrbt": REPO / "datasets" / "idrbt" / "images" / "Cheque 120613.tif",
}


def _mask(rec: dict) -> dict:
    def m(v):  # noqa: ANN001, ANN202
        s = str(v)
        return "•" * max(0, len(s) - 4) + s[-4:]
    f = rec["fields"]
    for name in ("account_number",):
        for k in ("value", "raw_text"):
            if f[name].get(k):
                f[name][k] = m(f[name][k])
    # handwritten text of a real cheque may contain a person's name (also when a detector box overlaps the payee
    # line), so every handwritten text field except the date is masked
    for name in ("payee", "amount_words", "amount_figures"):
        for k in ("value", "raw_text"):
            if f[name].get(k) is not None:
                f[name][k] = "<masked: real cheque>"
    for name in ("account_number", "payee", "amount_words", "amount_figures"):
        f[name]["provenance"]["normalisation"] = ["<masked: real cheque>"] if f[name]["provenance"]["normalisation"] else []
    for fl in f.values():  # local paths are machine-specific
        if fl["provenance"].get("crop_path"):
            fl["provenance"]["crop_path"] = "data/store/<crop_sha256>.png"
    rec["_note"] = "example from a REAL IDRBT cheque: account number and handwritten text masked in this file only"
    return rec


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    from core.canonical import build, verify_provenance
    from cv_core.extraction import ChequeExtractor
    from cv_core.formats.identify import FormatIdentifier
    from cv_core.formats.profiles import profile_for

    ex = ChequeExtractor(store_dir=STORE)
    ident = FormatIdentifier.from_registry(REPO / "models" / "registry.json")
    OUT.mkdir(parents=True, exist_ok=True)
    for label, path in EXAMPLES.items():
        if not path.is_file():
            print(f"skip {label}: {path} not present")
            continue
        data = path.read_bytes()
        img = cv2.imdecode(__import__("numpy").frombuffer(data, "uint8"), cv2.IMREAD_COLOR)
        fmt = ident.identify(img)
        prof = profile_for(fmt.format)
        res = ex.extract(img, data, date_window=False, fallback_profile=prof) if prof is not None else ex.extract(img, data, date_window=False)
        rec = build(res.fields, cheque_id=f"example-{label}", fmt=fmt.format, format_status=fmt.status, mode="presenting",
                    image={"sha256": hashlib.sha256(data).hexdigest(), "width": img.shape[1], "height": img.shape[0]},
                    detections=res.detections, extracted_at="(example run)")
        problems = verify_provenance(rec, path)
        counts: dict[str, int] = {}
        for f in rec.fields.values():
            counts[f.status] = counts.get(f.status, 0) + 1
        print(f"{label}: format={rec.format} ({fmt.status}) statuses={counts} provenance_problems={problems or 'none'}")
        doc = rec.model_dump(mode="json")
        doc["fields"] = {k: {**v, "provenance": {**v["provenance"], "normalisation": v["provenance"]["normalisation"][:3]}}
                         for k, v in doc["fields"].items()}  # keep the example readable
        if label == "idrbt":
            doc = _mask(doc)
        else:
            for fl in doc["fields"].values():
                if fl["provenance"].get("crop_path"):
                    fl["provenance"]["crop_path"] = "data/store/<crop_sha256>.png"
        (OUT / f"canonical_{label}.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
        print(f"  wrote {OUT / f'canonical_{label}.json'}")


if __name__ == "__main__":
    main()
