"""Printed-field reader benchmark: existing TrOCR-printed vs PaddleOCR on the SAME crops (Phase 5).

    python -m eval.printed_benchmark --dump DIR           # crops + manifest (no models)
    python -m eval.printed_benchmark --trocr DIR          # existing reader -> DIR/results_trocr.json
    <paddle-venv>\\python eval\\paddle_runner.py DIR     # PaddleOCR in an ISOLATED venv -> DIR/results_paddle.json
    python -m eval.printed_benchmark --compare DIR        # table

Crops come from KNOWN boxes (synthetic: rendered GT boxes; IDRBT: semi-automatic boxes) so the comparison measures
the readers, not the detector. Both readers' raw text goes through the SAME project parsers. Metrics: parsed value
exact; "contains" (ground truth appears in the alphanumeric-only raw output, i.e. read correctly even if a label like
'IFSC Code' was also read); CER of the alphanumeric output against the ground truth; seconds per crop.

IDRBT printed ground truth (IFSC, account number) was transcribed from the printed leaves by the assistant; each value
is identical on every leaf of that bank (visually checked). The values are real bank details, so they live in the
git-ignored datasets/idrbt/annotations/assistant/printed_fields.json, never in source code.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

import cv2

REPO = Path(__file__).resolve().parents[1]
IDRBT_PRINTED_FILE = REPO / "datasets" / "idrbt" / "annotations" / "assistant" / "printed_fields.json"


def idrbt_printed() -> dict[str, dict[str, str]]:
    """bank -> {"ifsc", "account_number"} (assistant-transcribed; see module docstring)."""
    return json.loads(IDRBT_PRINTED_FILE.read_text(encoding="utf-8"))["banks"]


def _alnum(s: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def dump(d: Path, n_synth: int) -> None:
    d.mkdir(parents=True, exist_ok=True)
    items = []
    syn = REPO / "data" / "synth" / "v1" / "test"
    for line in list(open(syn / "gt.jsonl", encoding="utf-8"))[:n_synth]:
        g = json.loads(line)
        img = cv2.imread(str(syn / "images" / Path(g["image_path"]).name))
        for f in ("ifsc", "account_number"):
            x1, y1, x2, y2 = (int(v) for v in g["boxes"][f][0])
            name = f"syn_{g['image_id']}_{f}.png"
            cv2.imwrite(str(d / name), img[max(0, y1 - 4):y2 + 4, max(0, x1 - 4):x2 + 4])
            items.append({"crop": name, "set": "cts2010_synthetic", "field": f, "gt": g["fields"][f]["text"]})
    import csv

    boxes = json.loads((REPO / "datasets" / "idrbt" / "annotations" / "boxes.json").read_text(encoding="utf-8"))
    printed_gt = idrbt_printed()
    for r in csv.DictReader(open(REPO / "datasets" / "idrbt" / "annotations" / "labels.csv", encoding="utf-8")):
        img = cv2.imread(str(REPO / "datasets" / "idrbt" / "images" / r["image_file"]))
        for f in ("ifsc", "account_number"):
            b = boxes[r["image_file"]]["boxes"].get(f)
            if not b:
                continue
            x1, y1, x2, y2 = (int(v) for v in b)
            name = f"idrbt_{r['cheque_no']}_{f}.png"
            cv2.imwrite(str(d / name), img[y1:y2, x1:x2])
            items.append({"crop": name, "set": f"idrbt/{r['bank'].split()[0].lower()}", "field": f, "gt": printed_gt[r["bank"]][f]})
    (d / "manifest.json").write_text(json.dumps(items, indent=1), encoding="utf-8")
    print(f"{len(items)} crops -> {d}")


def run_trocr(d: Path) -> None:
    from cv_core.readers.base import load_readers_config
    from cv_core.readers.htr import TrOCREngine

    cfg = load_readers_config()["printed"]
    eng = TrOCREngine(cfg["model_id"], "auto", True, cfg["num_beams"], cfg["num_return_sequences"], cfg["max_new_tokens"])
    items = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    out = []
    t0 = time.perf_counter()
    for i in range(0, len(items), 16):
        batch = items[i:i + 16]
        res = eng.recognize_batch([cv2.imread(str(d / x["crop"])) for x in batch])
        out += [{"crop": x["crop"], "text": (r[0].text if r else "")} for x, r in zip(batch, res)]
    (d / "results_trocr.json").write_text(json.dumps({"reader": eng.model_ref, "sec_per_crop": (time.perf_counter() - t0) / len(items),
                                                      "results": out}, indent=1), encoding="utf-8")
    print("trocr done", len(out))


def compare(d: Path) -> dict:
    from rapidfuzz.distance import Levenshtein

    from cv_core.readers.printed import parse_account_number, parse_ifsc

    items = {x["crop"]: x for x in json.loads((d / "manifest.json").read_text(encoding="utf-8"))}
    table: dict = {}
    for reader in ("trocr", "paddle"):
        p = d / f"results_{reader}.json"
        if not p.is_file():
            continue
        res = json.loads(p.read_text(encoding="utf-8"))
        for r in res["results"]:
            x = items[r["crop"]]
            key = (x["set"].split("/")[0], x["field"])
            if x["field"] == "ifsc":
                pv = parse_ifsc(r["text"]).ifsc
            else:
                pv = parse_account_number(r["text"])[0]
            m = table.setdefault(reader, {}).setdefault(f"{key[0]}:{key[1]}", {"n": 0, "parsed_exact": 0, "contains": 0, "cer": 0.0})
            m["n"] += 1
            m["parsed_exact"] += pv == x["gt"]
            m["contains"] += x["gt"] in _alnum(r["text"])
            m["cer"] += Levenshtein.distance(_alnum(r["text"]), x["gt"]) / len(x["gt"])
        for m in table[reader].values():
            m["cer"] = round(m["cer"] / m["n"], 3)
        table[reader]["_sec_per_crop"] = round(res.get("sec_per_crop", 0), 3)
        table[reader]["_reader"] = res.get("reader")
    (REPO / "reports" / "detection" / "printed_benchmark.json").write_text(json.dumps(table, indent=1), encoding="utf-8")
    keys = sorted({k for t in table.values() for k in t if not k.startswith("_")})
    print(f"{'set:field':30}" + "".join(f"{r + ' exact':>14}{r + ' contains':>16}{r + ' CER':>12}" for r in table))
    for k in keys:
        row = ""
        for r, t in table.items():
            m = t.get(k)
            row += f"{m['parsed_exact']:>8}/{m['n']:<5}{m['contains']:>10}/{m['n']:<5}{m['cer']:>12}" if m else " " * 42
        print(f"{k:30}{row}")
    print({r: t["_sec_per_crop"] for r, t in table.items()}, "s/crop")
    return table


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", type=Path)
    ap.add_argument("--trocr", type=Path)
    ap.add_argument("--compare", type=Path)
    ap.add_argument("--n-synth", type=int, default=150)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if a.dump:
        dump(a.dump, a.n_synth)
    if a.trocr:
        run_trocr(a.trocr)
    if a.compare:
        compare(a.compare)


if __name__ == "__main__":
    main()
