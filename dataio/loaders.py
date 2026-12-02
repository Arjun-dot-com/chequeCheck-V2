"""Dataset loaders (Phase 6). Each source keeps its own files and schema; a loader only MAPS it to ``Sample``.

    load("cts2010_synthetic", split="test")    data/synth/v1         generator ground truth (fields + boxes)
    load("cts2010_printout", split="test")     data/printout         photographed CTS-2010 printouts, writer split
    load("idrbt", split="train")               datasets/idrbt        real leaves; source metadata + derived amounts,
                                                                     assistant-made boxes/printed values, human store
    python -m dataio.loaders                    # inventory: samples, splits, label sources per field

Nothing here invents ground truth: a field without a label is simply absent from ``Sample.fields``.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

from dataio import splits
from dataio.annotations import AnnotationStore
from dataio.schema import BoxLabel, FieldTruth, Provenance, Sample

REPO = Path(__file__).resolve().parents[1]
SYN = REPO / "data" / "synth" / "v1"
PRINTOUT = REPO / "data" / "printout"
IDR = REPO / "datasets" / "idrbt"
FIELDS = ("bank_block", "ifsc", "account_number", "payee", "amount_words", "amount_figures", "date", "signature", "micr_line")


def _rel(p: Path) -> str:
    return p.resolve().relative_to(REPO).as_posix()


def _sha12(*paths: Path) -> str:
    h = hashlib.sha256()
    for p in paths:
        if p.is_file():
            h.update(p.read_bytes())
    return h.hexdigest()[:12]


def date_iso(ddmmyyyy: str | None) -> str | None:
    """ISO date for an 8-digit DDMMYYYY string; None if it is not a real calendar date. Digits are never altered."""
    s = "".join(ch for ch in (ddmmyyyy or "") if ch.isdigit())
    if len(s) != 8:
        return None
    try:
        return dt.date(int(s[4:]), int(s[2:4]), int(s[:2])).isoformat()
    except ValueError:
        return None


# ------------------------------------------------------------------ CTS-2010 synthetic
def _synthetic(split: str | None) -> Iterator[Sample]:
    man = json.loads((SYN / "manifest.json").read_text(encoding="utf-8"))
    version = f"{man.get('config_version')}/seed{man.get('seed')}"
    for sp in ([split] if split else ["train", "val", "test"]):
        prov = Provenance(source="generator", detail=f"synthetic renderer {version}", status="exact")
        for line in open(SYN / sp / "gt.jsonl", encoding="utf-8"):
            g = json.loads(line)
            fields = {}
            for f, v in g["fields"].items():
                norm = v.get("normalised") or {}
                value = next(iter(norm.values())) if len(norm) == 1 else (norm or None)
                fields[f] = FieldTruth(field=f, text=v.get("text"), value=value, handwritten=v.get("handwritten"),
                                       scoring="exact" if value is not None else "none", provenance=prov)
            boxes = {f: [BoxLabel(field=f, box=b, provenance=prov) for b in bl] for f, bl in (g.get("boxes") or {}).items()}
            yield Sample(sample_id=f"cts2010_synthetic/{g['image_id']}", dataset="cts2010_synthetic", dataset_version=version,
                         split=sp, image_path=_rel(SYN / sp / g["image_path"]), cheque_format="cts2010",
                         layout=(fields.get("bank_block").value if fields.get("bank_block") else None),
                         groups={"font_pool": sp, "handwriting_font": g.get("fonts", {}).get("words", "")},
                         annotation_schema=g.get("schema_version", "gt-1.0.0"), fields=fields, boxes=boxes)


# ------------------------------------------------------------------ CTS-2010 printouts
def _printout(split: str | None) -> Iterator[Sample]:
    labels = PRINTOUT / "labels.csv"
    version = f"printout/{_sha12(labels)}"
    prov = Provenance(source="source_metadata", status="unverified",
                      detail="data/printout/labels.csv: the template values each writer copied by hand (matching: data/printout/MATCHES.md)")
    for r in csv.DictReader(open(labels, encoding="utf-8")):
        sp = splits.PRINTOUT_SPLITS.get(r["writer_id"].strip())
        if not r["photo_file"] or not (PRINTOUT / "photos" / r["photo_file"]).is_file() or sp is None:
            continue
        if split and sp != split:
            continue
        pa = int(r["amount_paise"]) if r["amount_paise"] else None
        di = date_iso(r["date_ddmmyyyy"])
        fv = {"ifsc": (r["ifsc"], r["ifsc"], False), "account_number": (r["account_number"], r["account_number"], False),
              "micr_line": (r["micr_line"], None, False), "payee": (r["payee"], r["payee"], True),
              "amount_words": (r["amount_words"], pa, True), "amount_figures": (r["amount_figures"], pa, True),
              "date": (r["date_ddmmyyyy"], di, True)}
        fields = {f: FieldTruth(field=f, text=t, value=v, handwritten=hw, provenance=prov,
                                scoring="tokens" if f == "payee" else ("exact" if v is not None else "none"))
                  for f, (t, v, hw) in fv.items() if t}
        notes = [r["notes"]] if r.get("notes") else []
        if r["date_ddmmyyyy"] and di is None:
            notes.append("written date is not a valid calendar date (kept as written)")
        yield Sample(sample_id=f"cts2010_printout/{r['template_id']}", dataset="cts2010_printout", dataset_version=version,
                     split=sp, image_path=_rel(PRINTOUT / "photos" / r["photo_file"]), cheque_format="cts2010",
                     layout=r["bank_name"], groups={"writer": r["writer_id"].strip()}, annotation_schema="printout-labels-csv",
                     fields=fields, notes=notes)


# ------------------------------------------------------------------ IDRBT
def _idrbt_printed() -> tuple[dict, str]:
    p = IDR / "annotations" / "assistant" / "printed_fields.json"
    if not p.is_file():
        return {}, ""
    d = json.loads(p.read_text(encoding="utf-8"))
    return d["banks"], d["detail"]


def _idrbt(split: str | None, store: AnnotationStore | None = None) -> Iterator[Sample]:
    labels, boxes_p = IDR / "annotations" / "labels.csv", IDR / "annotations" / "boxes.json"
    store = store or AnnotationStore("idrbt")
    version = f"idrbt/labels-{_sha12(labels)}/boxes-{_sha12(boxes_p)}/human-{_sha12(store.path)}/{splits.IDRBT_SPLIT_VERSION}"
    assignment = splits.idrbt_assignment()
    boxes = json.loads(boxes_p.read_text(encoding="utf-8")) if boxes_p.is_file() else {}
    printed, printed_detail = _idrbt_printed()
    human = store.latest()
    meta = Provenance(source="source_metadata", status="unverified", detail="datasets/idrbt/metadata/DATA.xlsx via annotations/labels.csv")
    for r in sorted(csv.DictReader(open(labels, encoding="utf-8")), key=lambda r: r["cheque_no"]):
        sp = assignment[r["image_file"]]
        if split and sp != split:
            continue
        sid = f"idrbt/{r['image_file']}"
        fields: dict[str, FieldTruth] = {}
        fields["payee"] = FieldTruth(field="payee", parts={"writer1": r["w1_payee"], "writer2": r["w2_payee"]}, handwritten=True,
                                     scoring="tokens", provenance=meta)
        ok = r["derived_status"] == "consistent"
        drv = Provenance(source="derived_rule", status="unverified" if ok else "flagged",
                         detail=f"combined amount derived from both writers' entries (eval/idrbt_inspect.py); status {r['derived_status']}")
        pa = int(r["derived_amount_paise"]) if r["derived_amount_paise"] else None
        for f, part in (("amount_words", "amount_words"), ("amount_figures", "amount_figures")):
            fields[f] = FieldTruth(field=f, text=r["derived_amount_words"] if f == "amount_words" and ok else None, value=pa if ok else None,
                                   parts={"writer1": r[f"w1_{part}"], "writer2": r[f"w2_{part}"]}, handwritten=True,
                                   scoring="exact" if ok and pa is not None else "none", provenance=drv)
        bank_gt = printed.get(r["bank"], {})
        for f in ("ifsc", "account_number"):
            if f in bank_gt:
                fields[f] = FieldTruth(field=f, text=bank_gt[f], value=bank_gt[f], handwritten=False,
                                       provenance=Provenance(source="assistant_transcribed", detail=printed_detail))
        sample_boxes: dict[str, list[BoxLabel]] = {}
        entry = boxes.get(r["image_file"], {})
        gen = Provenance(source="assistant_generated", detail=entry.get("method", "") + f" [{entry.get('version', 'v1')}]")
        for f, b in entry.get("boxes", {}).items():
            sample_boxes[f] = [BoxLabel(field=f, box=b, provenance=gen)]
        # human store LAST so it overrides / is listed first
        for (s_id, kind, f), rec in human.items():
            if s_id != r["image_file"]:
                continue
            hp = Provenance(source="human", status=rec["status"], annotator=rec["annotator"], created_at=rec["created_at"],
                            detail=f"annotation store record {rec['record_id']}")
            if kind == "box":
                sample_boxes[f] = [BoxLabel(field=f, box=rec["value"] or [0, 0, 0, 0], provenance=hp)] + sample_boxes.get(f, [])
            else:
                txt = rec["value"]
                val = date_iso(txt) if f == "date" else txt
                fields[f] = FieldTruth(field=f, text=txt, value=val, handwritten=f in ("payee", "amount_words", "amount_figures", "date"),
                                       scoring="exact" if val is not None else "none", provenance=hp,
                                       parts=fields[f].parts if f in fields else {})
        yield Sample(sample_id=sid, dataset="idrbt", dataset_version=version, split=sp,
                     image_path=_rel(IDR / "images" / r["image_file"]), cheque_format="idrbt",
                     layout=f"idrbt/{r['bank'].split()[0].lower()}",
                     groups={"writer1": r["writer1_id"], "writer2": r["writer2_id"], "cheque": r["cheque_no"]},
                     annotation_schema="idrbt-labels-csv+boxes-json+human-store", fields=fields, boxes=sample_boxes,
                     notes=[x for x in [r.get("flags", "")] if x])


DATASETS = {"cts2010_synthetic": _synthetic, "cts2010_printout": _printout, "idrbt": _idrbt}


def load(dataset: str, split: str | None = None) -> list[Sample]:
    if dataset not in DATASETS:
        raise KeyError(f"unknown dataset {dataset!r}; known: {sorted(DATASETS)}")
    return list(DATASETS[dataset](split))


def load_all(split: str | None = None) -> dict[str, list[Sample]]:
    return {d: load(d, split) for d in DATASETS}


def inventory() -> dict:
    out = {}
    for d in DATASETS:
        ss = load(d)
        out[d] = {"version": ss[0].dataset_version if ss else None, "n": len(ss), "splits": dict(Counter(s.split for s in ss)),
                  "field_labels": {f: dict(Counter(f"{s.fields[f].provenance.source}:{s.fields[f].provenance.status}" for s in ss if f in s.fields))
                                   for f in FIELDS},
                  "box_labels": {f: dict(Counter(s.boxes[f][0].provenance.source for s in ss if s.boxes.get(f))) for f in FIELDS}}
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(inventory(), indent=1))
