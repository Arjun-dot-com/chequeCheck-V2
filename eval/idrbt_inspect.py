"""IDRBT Indian Bank Cheque Image Dataset - inspection, inventory and label preparation (Phase 2).

    python -m eval.idrbt_inspect                       # extract if needed, inspect, write inventory + labels + report
    python -m eval.idrbt_inspect --no-extract          # images already in datasets/idrbt/images
    python -m eval.idrbt_inspect --skip-visuals        # no sample sheets (faster)

Layout (the original ZIP is never modified; source images keep their original file names):

    datasets/idrbt/raw/idrbt_dataset.zip         original archive
    datasets/idrbt/images/Cheque NNNNNN.tif       112 source images (extracted as-is)
    datasets/idrbt/metadata/DATA.xlsx             original spreadsheet (extracted as-is)
    datasets/idrbt/metadata/inventory.csv         per-image technical inventory          (generated)
    datasets/idrbt/metadata/pens.csv              pen id -> pen name, ink colour          (generated, from DATA.xlsx sheet 2)
    datasets/idrbt/annotations/labels.csv         per-cheque transcriptions + derived values + QA flags (generated)
    reports/idrbt/{REPORT.md, summary.json, *.jpg} report, summary and visual sheets  (generated)

Ground truth is taken ONLY from DATA.xlsx. Derived values (the amount after the second writer's alteration) are
computed by a stated rule and validated with the project's own parsers; rows where they do not agree are flagged
for manual verification instead of being "fixed". Nothing is invented for fields the spreadsheet does not label.

Privacy: the spreadsheet's writer sheet contains contributors' names; only writer IDs are copied into generated files.
The images themselves show account numbers and printed names - keep the dataset local (datasets/ is git-ignored).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import statistics
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

REPO = Path(__file__).resolve().parents[1]
ROOT = REPO / "datasets" / "idrbt"
ZIP = ROOT / "raw" / "idrbt_dataset.zip"
IMAGES = ROOT / "images"
META = ROOT / "metadata"
ANN = ROOT / "annotations"
REPORT = REPO / "reports" / "idrbt"
IMG_EXT = (".tif", ".tiff", ".png", ".jpg", ".jpeg", ".bmp")
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


# ------------------------------------------------------------------ extraction
def extract(zip_path: Path) -> dict:
    """Extract images -> images/, other files -> metadata/, keeping original file names. Idempotent."""
    if not zip_path.is_file():
        raise SystemExit(f"ZIP not found: {zip_path}")
    z = zipfile.ZipFile(zip_path)
    bad = z.testzip()
    info = {"zip": str(zip_path.relative_to(REPO)), "zip_bytes": zip_path.stat().st_size, "crc_check": "ok" if bad is None else f"FAILED at {bad}",
            "entries": [], "extracted": 0, "skipped_existing": 0}
    IMAGES.mkdir(parents=True, exist_ok=True)
    META.mkdir(parents=True, exist_ok=True)
    ANN.mkdir(parents=True, exist_ok=True)
    names = Counter(Path(i.filename).name for i in z.infolist() if not i.is_dir())
    for i in z.infolist():
        if i.is_dir():
            continue
        info["entries"].append({"path": i.filename, "bytes": i.file_size})
        name = Path(i.filename).name
        if names[name] > 1:
            raise SystemExit(f"duplicate file name inside ZIP ({name}); extraction would overwrite - handle manually")
        dest = (IMAGES if name.lower().endswith(IMG_EXT) else META) / name
        if dest.is_file() and dest.stat().st_size == i.file_size:
            info["skipped_existing"] += 1
            continue
        with z.open(i) as src, open(dest, "wb") as out:
            shutil.copyfileobj(src, out)
        info["extracted"] += 1
    return info


# ------------------------------------------------------------------ spreadsheet (stdlib only: no openpyxl dependency)
def read_xlsx(path: Path) -> dict[str, list[dict[str, str | None]]]:
    x = zipfile.ZipFile(path)
    shared = []
    if "xl/sharedStrings.xml" in x.namelist():
        shared = ["".join(t.text or "" for t in si.iter(_NS + "t")) for si in ET.fromstring(x.read("xl/sharedStrings.xml")).findall(_NS + "si")]
    wb = ET.fromstring(x.read("xl/workbook.xml"))
    rels = ET.fromstring(x.read("xl/_rels/workbook.xml.rels"))
    target = {r.get("Id"): r.get("Target") for r in rels}
    out: dict[str, list[dict]] = {}
    for sh in wb.iter(_NS + "sheet"):
        rid = sh.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        root = ET.fromstring(x.read("xl/" + target[rid].lstrip("/").replace("xl/", "")))
        rows = []
        for r in root.iter(_NS + "row"):
            d: dict[str, str | None] = {}
            for c in r.findall(_NS + "c"):
                v, t = c.find(_NS + "v"), c.get("t")
                if t == "inlineStr":
                    val = "".join(tt.text or "" for tt in c.iter(_NS + "t"))
                elif v is None:
                    val = None
                else:
                    val = shared[int(v.text)] if t == "s" else v.text
                d[re.sub(r"\d", "", c.get("r"))] = val.strip() if isinstance(val, str) else val
            rows.append(d)
        out[sh.get("name")] = rows
    return out


def _split3(s: str | None) -> tuple[str | None, str | None, str | None, int]:
    parts = [p.strip() for p in (s or "").split(",")]
    n = len([p for p in parts if p])
    parts += [None] * (3 - len(parts))
    return parts[0] or None, parts[1] or None, parts[2] or None, n


def build_labels(sheets: dict) -> tuple[list[dict], list[dict], dict]:
    """-> (labels per cheque, pens, notes). Columns are found by HEADER TEXT, not position."""
    from cv_core.readers.amount_words import parse_amount_words

    main_name = next(n for n, rows in sheets.items() if rows and any("CHEQUE" in str(v).upper() for v in rows[0].values() if v))
    rows = sheets[main_name]
    hdr = {str(v).strip().upper(): k for k, v in rows[0].items() if v}

    def col(*keys: str) -> str:
        for h, k in hdr.items():
            if all(key in h for key in keys):
                return k
        raise SystemExit(f"column {keys} not found in sheet {main_name!r}: {list(hdr)}")

    c_no, c_u1, c_p1, c_t1 = col("CHEQUE"), col("USER", "1"), col("PEN", "1"), col("1", "WRI")
    c_u2, c_p2, c_t2, c_bank = col("USER", "2"), col("PEN", "2"), col("2", "WRI"), col("BANK")
    pens: list[dict] = []
    pen_sheet = next((rows for n, rows in sheets.items() if n != main_name and rows and any("PEN" in str(v).upper() for v in rows[0].values() if v)), [])
    if pen_sheet:
        ph = {str(v).strip().upper(): k for k, v in pen_sheet[0].items() if v}
        pk, pn, pc = ph.get("PEN ID"), next((k for h, k in ph.items() if h.startswith("PEN NAME")), None), ph.get("COLOR")
        for r in pen_sheet[1:]:
            if pk and r.get(pk):
                pens.append({"pen_id": r[pk], "pen_name": (r.get(pn) or "").strip() if pn else "", "ink_colour": (r.get(pc) or "").strip().lower() if pc else ""})
    colour = {p["pen_id"]: p["ink_colour"] for p in pens}

    labels = []
    for r in rows[1:]:
        if not r.get(c_no):
            continue
        no = re.sub(r"\D", "", str(r[c_no])).zfill(6)  # Excel dropped leading zeros (083654 -> 83654)
        p1, w1, f1, n1 = _split3(r.get(c_t1))
        p2, w2, f2, n2 = _split3(r.get(c_t2))
        flags = []
        w1p = parse_amount_words(w1).amount_paise if w1 else None
        f1d = re.sub(r"\D", "", f1 or "")
        f1p = int(f1d) * 100 if f1d else None
        if n2 < 3:
            flags.append(f"writer-2 text has {n2} part(s), expected 3")
        if w1 and w1p is None:
            flags.append("writer-1 words do not parse (spelling as labelled, e.g. 'fourty'/'eigthy'?)")
        if w1p is not None and f1p is not None and w1p != f1p:
            flags.append(f"writer-1 words ({w1p // 100}) != writer-1 figures ({f1p // 100})")
        # Derived final amount under the rule observed on sampled images: writer 2 PREPENDS to both amount fields.
        wc = f"{w2} {w1}" if w2 and w1 else None
        wcp = parse_amount_words(wc).amount_paise if wc else None
        fc_d = (re.sub(r"\D", "", f2 or "") + f1d) if f2 and f1d else ""
        fcp = int(fc_d) * 100 if fc_d else None
        if wc and wcp is None:
            flags.append("combined words do not parse")
        if wcp is not None and fcp is not None and wcp != fcp:
            flags.append(f"combined words ({wcp // 100}) != combined figures ({fcp // 100})")
        derived_ok = wcp is not None and wcp == fcp
        labels.append({
            "cheque_no": no, "image_file": f"Cheque {no}.tif", "bank": (r.get(c_bank) or "").strip(),
            "writer1_id": r.get(c_u1), "pen1_id": r.get(c_p1), "pen1_colour": colour.get(r.get(c_p1), ""),
            "w1_payee": p1, "w1_amount_words": w1, "w1_amount_figures": f1,
            "writer2_id": r.get(c_u2), "pen2_id": r.get(c_p2), "pen2_colour": colour.get(r.get(c_p2), ""),
            "w2_payee": p2, "w2_amount_words": w2, "w2_amount_figures": f2,
            "derived_amount_words": wc, "derived_amount_paise": wcp if derived_ok else None,
            "derived_status": "consistent" if derived_ok else "NEEDS_MANUAL_VERIFICATION",
            "same_ink_colour": colour.get(r.get(c_p1), "") == colour.get(r.get(c_p2), "") if colour else "",
            "flags": "; ".join(flags),
        })
    notes = {"main_sheet": main_name, "pen_sheet_rows": len(pens), "label_rows": len(labels),
             "derivation_rule": "final amount = writer-2 text PREPENDED to writer-1 text (words and figures); payee order is NOT "
                                "derived (observed both prefix and suffix, sometimes without a space)"}
    return labels, pens, notes


# ------------------------------------------------------------------ images
def dhash(gray: np.ndarray, size: int = 16) -> int:
    s = cv2.resize(gray, (size + 1, size), interpolation=cv2.INTER_AREA)
    bits = (s[:, 1:] > s[:, :-1]).flatten()
    return int("".join("1" if b else "0" for b in bits), 2)


def inspect_images(label_files: set[str]) -> tuple[list[dict], dict]:
    from PIL import Image

    rows = []
    for p in sorted(IMAGES.iterdir()):
        if not p.name.lower().endswith(IMG_EXT):
            continue
        rec: dict = {"image_file": p.name, "bytes": p.stat().st_size, "has_label_row": p.name in label_files}
        data = p.read_bytes()
        rec["sha256"] = hashlib.sha256(data).hexdigest()
        try:
            with Image.open(p) as im:
                rec.update(format=im.format, mode=im.mode, width=im.width, height=im.height,
                           dpi=round(float(im.info.get("dpi", (0, 0))[0]), 1) if im.info.get("dpi") else None,
                           compression=im.info.get("compression"), frames=getattr(im, "n_frames", 1))
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                raise ValueError("OpenCV could not decode")
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            rec.update(readable=True, channels=img.shape[2], orientation="landscape" if img.shape[1] >= img.shape[0] else "portrait",
                       aspect=round(img.shape[1] / img.shape[0], 3),
                       width_mm=round(img.shape[1] / rec["dpi"] * 25.4, 1) if rec.get("dpi") else None,
                       height_mm=round(img.shape[0] / rec["dpi"] * 25.4, 1) if rec.get("dpi") else None,
                       mean_brightness=round(float(gray.mean()), 1),
                       sharpness_laplacian_var=round(float(cv2.Laplacian(gray, cv2.CV_64F).var()), 1),
                       dhash=f"{dhash(gray):064x}")
        except Exception as exc:  # noqa: BLE001 - record and continue: a bad file must not stop the inventory
            rec.update(readable=False, error=str(exc))
        rows.append(rec)
    # exact and near duplicates
    by_sha = Counter(r["sha256"] for r in rows)
    exact = [[r["image_file"] for r in rows if r["sha256"] == s] for s, n in by_sha.items() if n > 1]
    near = []
    ok = [r for r in rows if r.get("dhash")]
    for i in range(len(ok)):
        for j in range(i + 1, len(ok)):
            d = bin(int(ok[i]["dhash"], 16) ^ int(ok[j]["dhash"], 16)).count("1")
            if d <= 6:
                near.append({"a": ok[i]["image_file"], "b": ok[j]["image_file"], "dhash_distance": d})
    return rows, {"exact_duplicates": exact, "near_duplicate_pairs": near}


# ------------------------------------------------------------------ visuals
def _thumb(img: np.ndarray, w: int) -> np.ndarray:
    return cv2.resize(img, (w, int(img.shape[0] * w / img.shape[1])), interpolation=cv2.INTER_AREA)


def _label(img: np.ndarray, text: str) -> np.ndarray:
    bar = np.full((28, img.shape[1], 3), 255, np.uint8)
    cv2.putText(bar, text, (6, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (20, 20, 160), 1, cv2.LINE_AA)
    return np.vstack([bar, img])


def _grid(tiles: list[np.ndarray], cols: int) -> np.ndarray:
    h = max(t.shape[0] for t in tiles)
    tiles = [np.vstack([t, np.full((h - t.shape[0], t.shape[1], 3), 255, np.uint8)]) for t in tiles]
    while len(tiles) % cols:
        tiles.append(np.full_like(tiles[0], 255))
    return np.vstack([np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)])


def visuals(labels: list[dict]) -> list[str]:
    """Per-bank samples; CTS-2010 template regions over IDRBT leaves; IDRBT vs CTS synthetic vs printout photos."""
    import yaml

    REPORT.mkdir(parents=True, exist_ok=True)
    out = []
    banks = sorted({lb["bank"] for lb in labels})
    # 1) samples per bank (3 each)
    tiles = []
    for b in banks:
        for lb in [x for x in labels if x["bank"] == b][:3]:
            img = cv2.imread(str(IMAGES / lb["image_file"]))
            if img is not None:
                tiles.append(_label(_thumb(img, 600), f"{b} - {lb['image_file']}"))
    cv2.imwrite(str(REPORT / "samples_by_bank.jpg"), _grid(tiles, 3), [cv2.IMWRITE_JPEG_QUALITY, 85])
    out.append("samples_by_bank.jpg")
    # 2) CTS-2010 template profile regions drawn on one leaf per bank (image assumed to be the leaf: flat scans)
    prof = yaml.safe_load((REPO / "config" / "profiles" / "cts2010.yaml").read_text(encoding="utf-8"))
    tiles = []
    for b in banks:
        lb = next(x for x in labels if x["bank"] == b)
        img = cv2.imread(str(IMAGES / lb["image_file"]))
        if img is None:
            continue
        h, w = img.shape[:2]
        for name, (x1, y1, x2, y2) in prof["regions"].items():
            cv2.rectangle(img, (int(x1 * w), int(y1 * h)), (int(x2 * w), int(y2 * h)), (0, 0, 230), 4)
            cv2.putText(img, name, (int(x1 * w) + 6, int(y1 * h) + 34), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 230), 3)
        tiles.append(_label(_thumb(img, 760), f"{b}: CTS-2010 template regions ({prof['version']})"))
    cv2.imwrite(str(REPORT / "cts2010_template_on_idrbt.jpg"), _grid(tiles, 2), [cv2.IMWRITE_JPEG_QUALITY, 85])
    out.append("cts2010_template_on_idrbt.jpg")
    # 3) side by side: IDRBT scan vs CTS synthetic (P1 generator) vs printout phone photo
    comp = []
    first = cv2.imread(str(IMAGES / labels[0]["image_file"]))
    if first is not None:
        comp.append(_label(_thumb(first, 760), "IDRBT (flatbed scan, 300 DPI, real bank leaf)"))
    syn = sorted((REPO / "data" / "synth" / "v1" / "test" / "images").glob("*"))[:1]
    if syn:
        comp.append(_label(_thumb(cv2.imread(str(syn[0])), 760), f"CTS-2010 synthetic (data/synth/v1, {syn[0].name})"))
    pr = sorted((REPO / "data" / "printout" / "photos").glob("*.jpg"))[:1]
    if pr:
        comp.append(_label(_thumb(cv2.imread(str(pr[0])), 760), f"Printout photo (phone scan, {pr[0].name})"))
    if comp:
        cv2.imwrite(str(REPORT / "idrbt_vs_cts2010.jpg"), _grid(comp, 1), [cv2.IMWRITE_JPEG_QUALITY, 85])
        out.append("idrbt_vs_cts2010.jpg")
    return out


# ------------------------------------------------------------------ report
def write_csv(path: Path, rows: list[dict]) -> None:
    keys: list[str] = []
    for r in rows:
        keys += [k for k in r if k not in keys]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--zip", type=Path, default=ZIP)
    ap.add_argument("--no-extract", action="store_true")
    ap.add_argument("--skip-visuals", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    ext = {"zip": str(a.zip), "skipped": True} if a.no_extract else extract(a.zip)
    xlsx = next(iter(sorted(META.glob("*.xlsx"))), None)
    if xlsx is None:
        raise SystemExit("no .xlsx metadata found in datasets/idrbt/metadata")
    labels, pens, notes = build_labels(read_xlsx(xlsx))
    images, dups = inspect_images({lb["image_file"] for lb in labels})
    present = {r["image_file"] for r in images}
    missing_images = [lb["image_file"] for lb in labels if lb["image_file"] not in present]
    unlabelled = sorted(present - {lb["image_file"] for lb in labels})
    unreadable = [r["image_file"] for r in images if not r.get("readable")]

    write_csv(META / "inventory.csv", images)
    write_csv(META / "pens.csv", pens)
    write_csv(ANN / "labels.csv", labels)
    vis = [] if a.skip_visuals else visuals(labels)

    ok = [r for r in images if r.get("readable")]
    stat = lambda k: {"min": min(r[k] for r in ok), "median": statistics.median(r[k] for r in ok), "max": max(r[k] for r in ok)} if ok else {}  # noqa: E731
    annotation_types = {
        "image_level_metadata": {"available": True, "fields": ["bank", "writer ids", "pen ids", "ink colour (via pens.csv)"], "count": len(labels)},
        "field_bounding_boxes": {"available": False, "count": 0},
        "handwritten_transcriptions": {"available": True, "fields": ["payee (2 parts)", "amount in words (2 parts)", "amount in figures (2 parts)"],
                                       "count": len(labels), "note": "per writer, NOT per field position; no date transcription"},
        "printed_field_transcriptions": {"available": False, "count": 0,
                                         "note": "cheque number is available from the file name (it equals the MICR serial); IFSC/account/bank address are not labelled"},
        "signature_annotations": {"available": False, "count": 0},
        "pen_ink_annotations": {"available": True, "count": len(labels), "fields": ["pen1_id", "pen2_id", "ink colour"],
                                "note": "per writer (which pen wrote which text), not per pixel/region"},
        "date_labels": {"available": False, "count": 0},
    }
    summary = {
        "extraction": {k: v for k, v in ext.items() if k != "entries"}, "zip_entries": len(ext.get("entries", [])),
        "images": len(images), "readable": len(ok), "unreadable": unreadable,
        "formats": dict(Counter(r.get("format") for r in images)), "modes": dict(Counter(r.get("mode") for r in images)),
        "dpi": dict(Counter(r.get("dpi") for r in images)), "compression": dict(Counter(str(r.get("compression")) for r in images)),
        "orientation": dict(Counter(r.get("orientation") for r in ok)),
        "width_px": stat("width"), "height_px": stat("height"), "width_mm": stat("width_mm"), "height_mm": stat("height_mm"),
        "sharpness_laplacian_var": stat("sharpness_laplacian_var"), "mean_brightness": stat("mean_brightness"),
        "banks": dict(Counter(lb["bank"] for lb in labels)),
        "label_rows": len(labels), "images_without_label_row": unlabelled, "label_rows_without_image": missing_images,
        "duplicates": dups, "annotation_types": annotation_types, "label_notes": notes,
        "label_qa": {"derived_amount_consistent": sum(lb["derived_status"] == "consistent" for lb in labels),
                     "needs_manual_verification": sum(lb["derived_status"] != "consistent" for lb in labels),
                     "rows_with_flags": sum(bool(lb["flags"]) for lb in labels),
                     "same_ink_colour_pairs": sum(lb["same_ink_colour"] is True for lb in labels),
                     "flag_counts": dict(Counter(f.split(" (")[0] for lb in labels for f in lb["flags"].split("; ") if f))},
        "pens": len(pens), "ink_colours": dict(Counter(p["ink_colour"] for p in pens)),
        "visuals": vis,
    }
    REPORT.mkdir(parents=True, exist_ok=True)
    (REPORT / "summary.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("images", "readable", "unreadable", "formats", "dpi", "width_px", "height_px", "width_mm",
                                               "height_mm", "banks", "images_without_label_row", "label_rows_without_image",
                                               "duplicates", "label_qa", "ink_colours")}, indent=1, default=str))
    print(f"\nwrote {META / 'inventory.csv'}\nwrote {META / 'pens.csv'}\nwrote {ANN / 'labels.csv'}\nwrote {REPORT / 'summary.json'}"
          + "".join(f"\nwrote {REPORT / v}" for v in vis))


if __name__ == "__main__":
    main()
