"""Build, calibrate and evaluate the cheque format identifier (Phase 3).

    python -m eval.format_eval --explore            # dev-split similarity distributions (choose thresholds here)
    python -m eval.format_eval --build --min-sim S --min-margin M [--register]
                                                    # build the reference index, evaluate on TEST, write report
Splits (fixed, deterministic, by sorted id):
  references : IDRBT first 2 leaves per bank; synthetic TRAIN split, first 3 leaves per fictional bank
  dev        : IDRBT every other remaining leaf; synthetic VAL split (first 100)
  test       : IDRBT the remaining leaves; synthetic TEST split (first 200, held-out handwriting fonts);
               printout phone photos (28, capture shift)
Unknown-format tests (leave-family-out): rebuild the index WITHOUT one format's references; that format's images must
come out "unknown" - never the other format.
Nothing here reads bank names from the image; the bank label is used only to name reference layouts and score results.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np

from cv_core.formats.identify import FormatIdentifier, FormatIndex, family, fingerprint

REPO = Path(__file__).resolve().parents[1]
SYN = REPO / "data" / "synth" / "v1"
IDRBT = REPO / "datasets" / "idrbt"
OUT = REPO / "reports" / "formats"
INDEX_DIR = REPO / "models" / "formats"


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def _synth(split: str, n: int | None) -> list[dict]:
    out = []
    for line in open(SYN / split / "gt.jsonl", encoding="utf-8"):
        g = json.loads(line)
        out.append({"path": SYN / split / "images" / Path(g["image_path"]).name, "layout": "cts2010_synthetic/" + slug(g["fields"]["bank_block"]["normalised"]["bank_name"]),
                    "set": f"synthetic_{split}"})
        if n and len(out) >= n and split != "train":
            break
    return out


def splits() -> dict[str, list[dict]]:
    s: dict[str, list[dict]] = {"references": [], "dev": [], "test": []}
    idr = [r for r in csv.DictReader(open(IDRBT / "annotations" / "labels.csv", encoding="utf-8"))]
    by_bank: dict[str, list[dict]] = defaultdict(list)
    for r in sorted(idr, key=lambda r: r["cheque_no"]):
        by_bank[r["bank"]].append({"path": IDRBT / "images" / r["image_file"], "layout": "idrbt/" + slug(r["bank"].replace(" BANK", "")), "set": "idrbt"})
    for items in by_bank.values():
        s["references"] += items[:2]
        rest = items[2:]
        s["dev"] += rest[0::2]
        s["test"] += rest[1::2]
    train = defaultdict(list)
    for x in _synth("train", None)[:400]:
        train[x["layout"]].append(x)
    for items in train.values():
        s["references"] += items[:3]
    s["dev"] += _synth("val", 100)
    s["test"] += _synth("test", 200)
    for r in csv.DictReader(open(REPO / "data" / "printout" / "labels.csv", encoding="utf-8")):
        if r["photo_file"]:
            s["test"].append({"path": REPO / "data" / "printout" / "photos" / r["photo_file"],
                              "layout": "cts2010_synthetic/" + slug(r["bank_name"]), "set": "printout_photos"})
    return s


def vectors(items: list[dict]) -> np.ndarray:
    vs = []
    for x in items:
        img = cv2.imread(str(x["path"]))
        if img is None:
            raise SystemExit(f"cannot read {x['path']}")
        v, how = fingerprint(img)
        x["leaf_locator"] = how
        vs.append(v)
    return np.stack(vs)


def make_index(refs: list[dict], rv: np.ndarray, min_sim: float, min_margin: float, exclude_family: str | None = None) -> FormatIndex:
    keep = [i for i, r in enumerate(refs) if exclude_family is None or family(r["layout"]) != exclude_family]
    return FormatIndex(version=f"format-index-{dt.date.today():%Y%m%d}" + (f"-without-{exclude_family}" if exclude_family else ""),
                       layouts=[refs[i]["layout"] for i in keep], vectors=rv[keep],
                       references=[{"layout": refs[i]["layout"], "source": str(Path(refs[i]["path"]).relative_to(REPO)).replace("\\", "/")} for i in keep],
                       min_similarity=min_sim, min_margin=min_margin)


def explore() -> None:
    s = splits()
    refs, dev = s["references"], s["dev"]
    rv, dv = vectors(refs), vectors(dev)
    ident = FormatIdentifier(make_index(refs, rv, -1, -1))
    same, cross, margins = [], [], []
    for x, v in zip(dev, dv):
        sc = ident.scores(v)
        fam = family(x["layout"])
        same.append(max(s_ for l2, s_ in sc.items() if family(l2) == fam))
        cross.append(max(s_ for l2, s_ in sc.items() if family(l2) != fam))
        margins.append(same[-1] - cross[-1])
    q = lambda a, p: round(float(np.percentile(a, p)), 3)  # noqa: E731
    print(f"dev n={len(dev)} ({Counter(x['set'] for x in dev)}); references={len(refs)} ({Counter(family(r['layout']) for r in refs)})")
    for name, arr in (("same-format nearest sim", same), ("other-format nearest sim", cross), ("margin", margins)):
        print(f"{name:26} min {q(arr, 0)}  p5 {q(arr, 5)}  p50 {q(arr, 50)}  p95 {q(arr, 95)}  max {q(arr, 100)}")
    for st in sorted({x["set"] for x in dev}):
        idx = [i for i, x in enumerate(dev) if x["set"] == st]
        print(f"  {st:18} same min {min(same[i] for i in idx):.3f}  cross max {max(cross[i] for i in idx):.3f}  margin min {min(margins[i] for i in idx):.3f}")
    # threshold grid on DEV: zero wrong-format first, then most correct; ties -> stricter (more "unknown")
    pre = []
    for x, v in zip(dev, dv):
        sc = ident.scores(v)
        lay, sim = max(sc.items(), key=lambda kv: kv[1])
        other = max(s_ for l2, s_ in sc.items() if family(l2) != family(lay))
        pre.append((family(x["layout"]), family(lay), sim, sim - other))
    grid = []
    for ms in np.arange(0.30, 0.71, 0.025):
        for mm in np.arange(0.0, 0.31, 0.025):
            wrong = sum(1 for t, p, s_, m in pre if s_ >= ms and m >= mm and p != t)
            ok = sum(1 for t, p, s_, m in pre if s_ >= ms and m >= mm and p == t)
            grid.append((wrong, -ok, -ms, -mm))
    grid.sort()
    print("best dev thresholds (wrong, correct, min_sim, min_margin):")
    for w_, nok, nms, nmm in grid[:6]:
        print(f"  wrong={w_} correct={-nok}/{len(pre)} unknown={len(pre) + nok - w_} min_sim={-nms:.3f} min_margin={-nmm:.3f}")


def evaluate(items: list[dict], vs: np.ndarray, ident: FormatIdentifier) -> dict:
    rows = []
    t0 = time.perf_counter()
    for x, v in zip(items, vs):
        sc = ident.scores(v)
        ranked = sorted(sc.items(), key=lambda kv: -kv[1])
        lay, sim = ranked[0]
        other = max((s_ for l2, s_ in ranked if family(l2) != family(lay)), default=-1.0)
        ok = sim >= ident.index.min_similarity and sim - other >= ident.index.min_margin
        pred = family(lay) if ok else "unknown"
        rows.append({"path": str(Path(x["path"]).name), "set": x["set"], "true": family(x["layout"]), "pred": pred,
                     "layout_true": x["layout"], "layout_pred": lay, "similarity": round(sim, 4), "margin": round(sim - other, 4)})
    per = {}
    for st in sorted({r["set"] for r in rows}):
        rs = [r for r in rows if r["set"] == st]
        per[st] = {"n": len(rs), "correct": sum(r["pred"] == r["true"] for r in rs), "unknown": sum(r["pred"] == "unknown" for r in rs),
                   "WRONG_FORMAT": sum(r["pred"] not in (r["true"], "unknown") for r in rs),
                   "layout_correct_when_identified": sum(r["pred"] == r["true"] and r["layout_pred"] == r["layout_true"] for r in rs)}
    return {"per_set": per, "rows": rows, "ms_per_image_lookup": round((time.perf_counter() - t0) * 1000 / max(1, len(rows)), 3)}


def build(min_sim: float, min_margin: float, register: bool) -> None:
    s = splits()
    refs = s["references"]
    rv = vectors(refs)
    tests = s["test"]
    t0 = time.perf_counter()
    tv = vectors(tests)
    fp_ms = round((time.perf_counter() - t0) * 1000 / len(tests), 1)
    index = make_index(refs, rv, min_sim, min_margin)
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    path = INDEX_DIR / f"{index.version}.npz"
    sha = index.save(path)
    main = evaluate(tests, tv, FormatIdentifier(FormatIndex.load(path)))
    unknown_tests = {}
    for fam in ("idrbt", "cts2010_synthetic"):
        ev = evaluate(tests, tv, FormatIdentifier(make_index(refs, rv, min_sim, min_margin, exclude_family=fam)))
        held = [r for r in ev["rows"] if r["true"] == fam]
        unknown_tests[f"without_{fam}_references"] = {
            "n_images_of_that_format": len(held), "came_out_unknown": sum(r["pred"] == "unknown" for r in held),
            "MISCLASSIFIED_AS_OTHER_FORMAT": sum(r["pred"] not in ("unknown", fam) for r in held)}
    result = {"index_version": index.version, "index_sha256": sha, "index_path": str(path.relative_to(REPO)).replace("\\", "/"),
              "thresholds": {"min_similarity": min_sim, "min_margin": min_margin}, "n_references": len(refs),
              "references_per_format": dict(Counter(family(r["layout"]) for r in refs)), "fingerprint_ms_per_image": fp_ms,
              "test": main["per_set"], "lookup_ms": main["ms_per_image_lookup"], "unknown_format_tests": unknown_tests,
              "errors": [r for r in main["rows"] if r["pred"] != r["true"]]}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "format_eval.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "errors"}, indent=1))
    print(f"errors ({len(result['errors'])}):", result["errors"][:12])
    if register:
        from cv_core.model_registry import ModelRegistry

        reg = ModelRegistry(REPO / "models" / "registry.json")
        tot = {k: sum(v[k] for v in main["per_set"].values()) for k in ("n", "correct", "unknown", "WRONG_FORMAT")}
        entry = reg.register(task=FormatIdentifier.TASK, version=index.version, file_path=path,
                             training_data_version="references: IDRBT first 2 leaves per bank + synthetic TRAIN first 3 per bank",
                             eval_report_path="reports/formats/REPORT.md",
                             metrics={"test_accuracy": round(tot["correct"] / tot["n"], 4), "test_unknown_rate": round(tot["unknown"] / tot["n"], 4),
                                      "test_wrong_format": float(tot["WRONG_FORMAT"])},
                             params={"min_similarity": min_sim, "min_margin": min_margin, "n_references": len(refs)},
                             notes="nearest-neighbour index of printed-header edge fingerprints (not a neural network); thresholds chosen on dev")
        reg.set_status(entry.id, "active")  # retires any previously active format index
        print("registered", entry.id, "as active")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--explore", action="store_true")
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--min-sim", type=float, default=0.5)
    ap.add_argument("--min-margin", type=float, default=0.1)
    ap.add_argument("--register", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if a.explore:
        explore()
    if a.build:
        build(a.min_sim, a.min_margin, a.register)


if __name__ == "__main__":
    main()
