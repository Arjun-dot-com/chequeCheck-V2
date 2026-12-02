"""Phase 7: evidence for WHICH validation assumptions hold on which cheque format (dev/train data only).

    python -m eval.rule_applicability --run        # extract (production pipeline) -> datasets/_eval/rule_applicability_items.json
    python -m eval.rule_applicability --report     # measurements -> reports/validation/applicability.json

Data: CTS-2010 synthetic VAL (first --n-synth), printouts dev (writer 1), IDRBT v2 TRAIN. No test split is used, so
the evidence for a rule's applicability never comes from the data later used to evaluate the system.

Measured per format:
  M1 MICR: share parsed into a known layout, layouts seen, and whether the parsed cheque number equals the true leaf
     number (synthetic: generator GT; printouts: labels.csv MICR line; IDRBT: the leaf number in the source metadata).
  M2 arrangement (detector boxes only - template-fallback boxes are positioned by construction and prove nothing):
       micr_bottom    : the MICR box centre is below every other detected field's centre
       date_top_right : the date box centre is right of the payee centre and above the amount-in-words centre
       sig_above_micr : the signature centre is above the MICR centre and right of the image centre
  M3 bank metadata: IDRBT layout (bank) vs the bank prefix of a confidently read IFSC; CTS-2010 synthetic MICR bank
     code vs the configured IFSC-prefix mapping (EX-06).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import cv2

REPO = Path(__file__).resolve().parents[1]
ITEMS = REPO / "datasets" / "_eval" / "rule_applicability_items.json"
OUT = REPO / "reports" / "validation" / "applicability.json"


def _truth_cheque_no(s) -> str | None:  # noqa: ANN001
    if s.dataset == "idrbt":
        return s.groups.get("cheque")
    m = s.fields.get("micr_line")
    if m is None:
        return None
    if isinstance(m.value, dict):
        return m.value.get("cheque_number")
    from cv_core.readers.micr import parse_micr

    p, _ = parse_micr(m.text or "")
    return p.get("cheque_number") if p else None


def run(n_synth: int) -> None:
    from cv_core.formats.identify import FormatIdentifier
    from cv_core.formats.profiles import profile_for
    from dataio import load
    from eval.idrbt_fields import make_extractor

    samples = load("cts2010_synthetic", "val")[:n_synth] + load("cts2010_printout", "dev") + load("idrbt", "train")
    ex = make_extractor(None)
    ident = FormatIdentifier.from_registry(REPO / "models" / "registry.json")
    items = []
    for i, s in enumerate(samples, 1):
        img = cv2.imread(str(REPO / s.image_path))
        fmt = ident.identify(img)
        prof = profile_for(fmt.format)
        res = ex.extract(img, date_window=False, fallback_profile=prof) if prof is not None else ex.extract(img, date_window=False)
        items.append({
            "sample_id": s.sample_id, "dataset": s.dataset, "true_format": s.cheque_format, "layout": s.layout,
            "pred_format": fmt.format, "pred_layout": fmt.layout, "image_size": list(res.image_size),
            "truth_cheque_no": _truth_cheque_no(s),
            "fields": {k: {"state": v.state, "value": v.value_normalised} for k, v in res.fields.items()
                       if k in ("micr_line", "ifsc", "account_number", "date")},
            "boxes": {k: {"box": v["box_in_original"], "source": v["source"]} for k, v in res.detections.items()},
        })
        print(f"{i}/{len(samples)} {s.sample_id}", flush=True)
    ITEMS.parent.mkdir(parents=True, exist_ok=True)
    ITEMS.write_text(json.dumps(items, indent=1, default=str), encoding="utf-8")


def relations(it: dict) -> dict[str, bool | None]:
    """Each relation: True / False, or None when a needed box was not found BY THE DETECTOR (same code as the rules)."""
    from validation.layout_relations import evaluate

    return evaluate(it["boxes"], it["image_size"][0])


IDRBT_LAYOUT_IFSC_PREFIX = {"idrbt/axis": "UTIB", "idrbt/canara": "CNRB", "idrbt/icici": "ICIC", "idrbt/syndicate": "SYNB"}


def report() -> dict:
    from validation.rules_base import load_rules_config

    bank_codes = load_rules_config()["bank_codes"]
    items = json.loads(ITEMS.read_text(encoding="utf-8"))
    out: dict = {"data": "CTS-2010 synthetic VAL + printouts dev (writer 1) + IDRBT v2 TRAIN; no test split", "formats": {}}
    for fmt in ("cts2010", "idrbt"):
        xs = [x for x in items if x["true_format"] == fmt]
        m = {"n": len(xs), "datasets": dict(Counter(x["dataset"] for x in xs))}
        micr = [x["fields"].get("micr_line", {}) for x in xs]
        parsed = [(x, f) for x, f in zip(xs, micr) if isinstance(f.get("value"), dict)]
        m["M1_micr"] = {
            "parsed": len(parsed), "confident": sum(f.get("state") == "confident" for _, f in parsed),
            "layouts": dict(Counter(f["value"].get("layout") for _, f in parsed)),
            "cheque_no_checked": sum(1 for x, _ in parsed if x["truth_cheque_no"]),
            "cheque_no_equal": sum(1 for x, f in parsed if x["truth_cheque_no"] and f["value"].get("cheque_number") == x["truth_cheque_no"]),
            "cheque_no_equal_confident": sum(1 for x, f in parsed if x["truth_cheque_no"] and f.get("state") == "confident"
                                             and f["value"].get("cheque_number") == x["truth_cheque_no"]),
            "confident_but_cheque_no_wrong": sum(1 for x, f in parsed if x["truth_cheque_no"] and f.get("state") == "confident"
                                                 and f["value"].get("cheque_number") != x["truth_cheque_no"])}
        rel = [relations(x) for x in xs]
        m["M2_arrangement"] = {k: {"holds": sum(r[k] is True for r in rel), "violated": sum(r[k] is False for r in rel),
                                   "undetermined": sum(r[k] is None for r in rel)} for k in ("micr_bottom", "date_top_right", "sig_above_micr")}
        if fmt == "idrbt":
            conf = [(x, x["fields"]["ifsc"]["value"]) for x in xs if x["fields"].get("ifsc", {}).get("state") == "confident"]
            m["M3_layout_vs_ifsc_prefix"] = {"confident_ifsc": len(conf),
                                             "consistent": sum(str(v)[:4] == IDRBT_LAYOUT_IFSC_PREFIX.get(x["layout"]) for x, v in conf),
                                             "inconsistent": sum(str(v)[:4] != IDRBT_LAYOUT_IFSC_PREFIX.get(x["layout"]) for x, v in conf)}
            m["M3_micr_bank_code_mapping"] = "no authoritative IFSC-prefix -> MICR bank-code mapping for real banks in config"
        else:
            ok = bad = nmap = 0
            for x in xs:
                f, i = x["fields"].get("micr_line", {}), x["fields"].get("ifsc", {})
                if f.get("state") == "confident" and i.get("state") == "confident" and isinstance(f.get("value"), dict):
                    exp = bank_codes.get(str(i["value"])[:4])
                    if exp is None:
                        nmap += 1
                    elif f["value"].get("bank_code") == exp:
                        ok += 1
                    else:
                        bad += 1
            m["M3_ex06_micr_bank_code"] = {"consistent": ok, "inconsistent": bad, "no_mapping": nmap}
        m["format_identification"] = dict(Counter(x["pred_format"] for x in xs))
        out["formats"][fmt] = m
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--n-synth", type=int, default=60)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if a.run:
        run(a.n_synth)
    if a.report:
        print(json.dumps(report(), indent=1))


if __name__ == "__main__":
    main()
