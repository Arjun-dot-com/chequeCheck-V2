"""Annotation workflow for IDRBT (Phase 6): collect HUMAN labels where the dataset has none.

    python -m dataio.annotate status                                   # coverage + what the sources lack
    python -m dataio.annotate review --annotator "A. Kumar" --task box:amount_figures --split test
    python -m dataio.annotate review --annotator "A. Kumar" --task text:date --split test --limit 20

Tasks
  box:<field>   draw / confirm the field's box. The assistant-generated box is shown as a SUGGESTION (yellow).
                keys: a = accept suggestion   e = draw a new box (drag, then ENTER)   n = field absent
                      u = unreadable          s = skip                               q = quit
  text:<field>  transcribe the field (date, micr_line, ifsc, account_number, payee, amount_words, amount_figures).
                The crop is shown; type the text in the console.
                ENTER = accept the shown suggestion (if any)   text = enter/correct   - = absent   ? = unreadable
                s = skip   q = quit.   Dates: type DD/MM/YYYY exactly as written - an impossible date is stored AS
                WRITTEN and flagged, never "fixed".
Every decision is appended to datasets/idrbt/annotations/human/annotations.jsonl with the annotator's name, a
timestamp, the status and the suggestion that was shown. Source files are never modified.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from collections.abc import Callable

from dataio.annotations import AnnotationStore, make_record, validate_annotator
from dataio.loaders import FIELDS, REPO, date_iso, load
from dataio.schema import Sample

# fields the IDRBT source metadata does not transcribe at all (found in Phase 2/6 inspection)
SOURCE_GAPS = {
    "date": "handwritten on every leaf; no transcription in DATA.xlsx",
    "micr_line": "printed E-13B line; no transcription",
    "ifsc": "printed; only an assistant transcription per bank (needs human verification)",
    "account_number": "printed; only an assistant transcription per bank (needs human verification)",
    "payee": "per-writer text exists, but not the combined text as it appears after alteration",
    "amount_words": "combined text derived by rule; 15 leaves flagged NEEDS_MANUAL_VERIFICATION",
    "amount_figures": "combined value derived by rule; written form (commas, '/-') not transcribed",
    "boxes": "no human boxes for any field; only assistant-generated semi-automatic boxes",
}

BoxAsk = Callable[[Sample, str, list[float] | None], tuple[str, list[float] | None]]
TextAsk = Callable[[Sample, str, str | None], tuple[str, str | None]]


def suggestion_for(s: Sample, kind: str, field: str) -> dict | None:
    if kind == "box":
        b = next((x for x in s.boxes.get(field, []) if x.provenance.source != "human"), None)
        return {"value": b.box, "source": b.provenance.source} if b else None
    f = s.fields.get(field)
    if f is None or f.provenance.source == "human":
        return None
    if field == "amount_figures":
        return None  # only a numeric value is known, not the written form - nothing honest to pre-fill
    if f.text:
        return {"value": f.text, "source": f.provenance.source}
    return None


def pending(samples: list[Sample], store: AnnotationStore, kind: str, field: str, redo: bool = False) -> list[Sample]:
    done = store.latest()
    return [s for s in samples if redo or (s.image_path.split("/")[-1], kind, field) not in done]


def review(samples: list[Sample], store: AnnotationStore, annotator: str, kind: str, field: str,
           ask_box: BoxAsk | None = None, ask_text: TextAsk | None = None, limit: int | None = None) -> Counter:
    validate_annotator(annotator)
    stats: Counter = Counter()
    for s in samples[: limit or None]:
        local_id = s.image_path.split("/")[-1]
        sug = suggestion_for(s, kind, field)
        if kind == "box":
            status, value = ask_box(s, field, sug["value"] if sug else None)  # type: ignore[misc]
        else:
            status, value = ask_text(s, field, sug["value"] if sug else None)  # type: ignore[misc]
        if status == "quit":
            break
        if status == "skip":
            stats["skipped"] += 1
            continue
        if status == "corrected" and sug is not None and value == sug["value"]:
            status = "accepted"
        store.append(make_record(dataset=s.dataset, sample_id=local_id, kind=kind, field=field, value=value, status=status,
                                 annotator=annotator, suggestion=sug))
        stats[status] += 1
    return stats


# ------------------------------------------------------------------ interactive UI (OpenCV window + console)
def _cv_ask_box(s: Sample, field: str, sug: list[float] | None) -> tuple[str, list[float] | None]:
    import cv2

    img = cv2.imread(str(REPO / s.image_path))
    scale = min(1.0, 1400 / img.shape[1])
    view = cv2.resize(img, None, fx=scale, fy=scale)
    if sug:
        x1, y1, x2, y2 = (int(v * scale) for v in sug)
        cv2.rectangle(view, (x1, y1), (x2, y2), (0, 220, 255), 2)
    cv2.putText(view, f"{s.sample_id}  {field}:  a accept  e draw  n absent  u unreadable  s skip  q quit", (10, 24),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
    while True:
        cv2.imshow("annotate", view)
        k = chr(cv2.waitKey(0) & 0xFF)
        if k == "a" and sug:
            return "accepted", sug
        if k == "e":
            x, y, w, h = cv2.selectROI("annotate", view, showCrosshair=False)
            if w > 2 and h > 2:
                return "corrected", [x / scale, y / scale, (x + w) / scale, (y + h) / scale]
        if k in "nusq":
            return {"n": ("absent", None), "u": ("unreadable", None), "s": ("skip", None), "q": ("quit", None)}[k]


def _cv_ask_text(s: Sample, field: str, sug: str | None) -> tuple[str, str | None]:
    import cv2

    img = cv2.imread(str(REPO / s.image_path))
    b = s.best_box(field)
    if b is not None:
        x1, y1, x2, y2 = b.box
        px, py = (x2 - x1) * 0.15 + 10, (y2 - y1) * 0.4 + 10
        img = img[max(0, int(y1 - py)):int(y2 + py), max(0, int(x1 - px)):int(x2 + px)]
    cv2.imshow("annotate", cv2.resize(img, None, fx=min(2.0, 1200 / img.shape[1]), fy=min(2.0, 1200 / img.shape[1])))
    cv2.waitKey(1)
    hint = f" [ENTER = {sug!r}]" if sug else ""
    while True:
        t = input(f"{s.sample_id} {field}{hint}: ").strip()
        if t == "" and sug:
            return "accepted", sug
        if t in ("s", "q"):
            return ("skip" if t == "s" else "quit"), None
        if t in ("-", "?"):
            return ("absent" if t == "-" else "unreadable"), None
        if t == "":
            continue
        if field == "date":
            digits = re.sub(r"\D", "", t)
            if len(digits) != 8:
                print("  date must have 8 digits (DD/MM/YYYY); try again")
                continue
            if date_iso(digits) is None:
                print("  note: not a valid calendar date - stored exactly as written")
            return "corrected", digits
        return "corrected", t


# ------------------------------------------------------------------ status
def status(dataset: str = "idrbt") -> None:
    store = AnnotationStore(dataset)
    latest = store.latest()
    samples = load(dataset)
    by_split = Counter(s.split for s in samples)
    print(f"{dataset}: {len(samples)} samples {dict(by_split)}; human records: {len(store.records())} -> {store.path}")
    print(f"{'field':16}{'box: human':>14}{'text: human':>14}   source gap")
    for f in FIELDS:
        hb = Counter(r["status"] for (sid, k, ff), r in latest.items() if k == "box" and ff == f)
        ht = Counter(r["status"] for (sid, k, ff), r in latest.items() if k == "text" and ff == f)
        print(f"{f:16}{sum(hb.values()):>8}/{len(samples):<5}{sum(ht.values()):>8}/{len(samples):<5}  {SOURCE_GAPS.get(f, '')}")
    print("boxes:", SOURCE_GAPS["boxes"])
    annot = Counter(r["annotator"] for r in latest.values())
    if annot:
        print("annotators:", dict(annot))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    rv = sub.add_parser("review")
    rv.add_argument("--annotator", required=True)
    rv.add_argument("--task", required=True, help="box:<field> or text:<field>")
    rv.add_argument("--split", choices=["train", "test"])
    rv.add_argument("--limit", type=int)
    rv.add_argument("--redo", action="store_true", help="also show samples that already have a human record")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if a.cmd == "status":
        status()
        return
    kind, _, field = a.task.partition(":")
    if kind not in ("box", "text") or field not in FIELDS:
        raise SystemExit(f"bad --task {a.task!r}; fields: {FIELDS}")
    store = AnnotationStore("idrbt")
    todo = pending(load("idrbt", a.split), store, kind, field, a.redo)
    print(f"{len(todo)} pending for {a.task}; decisions go to {store.path}")
    stats = review(todo, store, a.annotator, kind, field, ask_box=_cv_ask_box, ask_text=_cv_ask_text, limit=a.limit)
    print(dict(stats))


if __name__ == "__main__":
    main()
