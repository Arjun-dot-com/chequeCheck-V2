"""Prepare the scanned printout set for evaluation. No OCR reader is used anywhere in this module.

    python -m eval.printout_prep extract   # embedded page JPEGs out of the PDF, bytes untouched
    python -m eval.printout_prep match     # page -> template by SIFT + RANSAC on PRINTED regions only
    python -m eval.printout_prep labels    # fill photo_file in labels.csv from the matches
    python -m eval.printout_prep review    # labelling sheets: date / payee / words / figures crops
    python -m eval.printout_prep all       # the four steps in order

Matching (``match``):
  1. Template side: SIFT keypoints restricted to the printed zones (bank block, IFSC, A/c box, MICR band,
     from config/profiles/cts2010.yaml, padded). Page side: keypoints over the whole page.
  2. Lowe ratio test, then RANSAC homography template->page; the score is the inlier count.
  3. Templates come in groups that share the bank block, IFSC and A/c number (consecutive leaves of one
     cheque book) and differ only in the MICR band's cheque number / transaction code. Inlier counts
     cannot separate those siblings, so within the best group the page is warped into each sibling's
     frame and the MICR band is compared pixel-wise (normalised cross-correlation of the ink).
     This is template matching of printed glyph images, not OCR.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
from pathlib import Path

import cv2
import numpy as np
import yaml
from pydantic import BaseModel

LOGGER = logging.getLogger(__name__)
REPO = Path(__file__).resolve().parents[1]
PRINTOUT = REPO / "data" / "printout"
PROFILE = REPO / "config" / "profiles" / "cts2010.yaml"
PRINTED_ZONES = ("bank_block", "ifsc", "account_number", "micr_line")
REVIEW_ZONES = ("date", "payee", "amount_words", "amount_figures")
WORK_W = 1400          # templates are resized to this width before feature extraction
MIN_INLIERS = 60       # below this a match is flagged low-confidence
MIN_MARGIN = 1.5       # best/runner-up inlier ratio (across DIFFERENT cheque books) below this is flagged
MICR_MIN_GAP = 0.10    # NCC gap between best and second sibling leaf below this is flagged


# ---------------------------------------------------------------- extraction
def extract_pages(pdf: Path, out_dir: Path) -> list[dict]:
    """Write each page's embedded image exactly as stored (no decode / re-encode)."""
    import pymupdf

    out_dir.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(str(pdf))
    rows = []
    for i, page in enumerate(doc, start=1):
        imgs = page.get_images(full=True)
        if len(imgs) != 1:
            raise ValueError(f"page {i}: expected exactly one embedded image, found {len(imgs)}")
        xref = imgs[0][0]
        info = doc.extract_image(xref)
        if info["ext"] not in ("jpeg", "jpg"):
            raise ValueError(f"page {i}: embedded image is {info['ext']}, not JPEG")
        if page.rotation:
            LOGGER.warning("page %d has /Rotate %d - the stored image is NOT rotated; matching handles rotation", i, page.rotation)
        path = out_dir / f"page_{i:02d}.jpg"
        path.write_bytes(info["image"])  # the DCT stream itself: byte-identical to the PDF content
        rows.append({"page": i, "file": path.name, "width": info["width"], "height": info["height"],
                     "bytes": len(info["image"]), "pdf_rotation": page.rotation})
    return rows


# ---------------------------------------------------------------- matching
def _profile_regions() -> dict[str, list[float]]:
    return yaml.safe_load(PROFILE.read_text(encoding="utf-8"))["regions"]


def _read(path: Path, flags: int = cv2.IMREAD_GRAYSCALE) -> np.ndarray:
    img = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), flags)
    if img is None:
        raise ValueError(f"cannot decode {path}")
    return img


def _zone_px(region: list[float], w: int, h: int, pad: float = 0.0) -> tuple[int, int, int, int]:
    x1, y1, x2, y2 = region
    return (max(0, int((x1 - pad) * w)), max(0, int((y1 - pad) * h)), min(w, int((x2 + pad) * w)), min(h, int((y2 + pad) * h)))


class TemplateFeatures(BaseModel, arbitrary_types_allowed=True):
    template_id: str
    group: str
    image: np.ndarray
    keypoints: list
    descriptors: np.ndarray


def load_templates(tpl_dir: Path, meta: list[dict], sift: cv2.SIFT) -> list[TemplateFeatures]:
    regions = _profile_regions()
    out = []
    for m in meta:
        img = _read(tpl_dir / f"{m['template_id']}.png")
        img = cv2.resize(img, (WORK_W, round(img.shape[0] * WORK_W / img.shape[1])), interpolation=cv2.INTER_AREA)
        h, w = img.shape
        mask = np.zeros_like(img)
        for z in PRINTED_ZONES:
            x1, y1, x2, y2 = _zone_px(regions[z], w, h, pad=0.02)
            mask[y1:y2, x1:x2] = 255
        kp, des = sift.detectAndCompute(img, mask)
        out.append(TemplateFeatures(template_id=m["template_id"], group=f"{m['ifsc']}|{m['account_number']}",
                                    image=img, keypoints=list(kp), descriptors=des))
    return out


def _homography(t: TemplateFeatures, kp_p: list, des_p: np.ndarray, matcher: cv2.BFMatcher) -> tuple[int, np.ndarray | None]:
    pairs = matcher.knnMatch(t.descriptors, des_p, k=2)
    good = [m for m, n in (p for p in pairs if len(p) == 2) if m.distance < 0.75 * n.distance]
    if len(good) < 8:
        return len(good) // 4, None
    src = np.float32([t.keypoints[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    dst = np.float32([kp_p[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    H, inl = cv2.findHomography(src, dst, cv2.RANSAC, 6.0)
    if H is None or inl is None:
        return 0, None
    return int(inl.sum()), H


def _ink(a: np.ndarray) -> np.ndarray:
    """Binary-ish ink map of a grey band: dark printed glyphs -> 1, paper -> 0 (Otsu)."""
    a = cv2.GaussianBlur(a, (3, 3), 0)
    _, b = cv2.threshold(a, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return (b > 0).astype(np.float32)


def _ncc(a: np.ndarray, b: np.ndarray) -> float:
    a = a - a.mean()
    b = b - b.mean()
    return float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-6))


def _micr_sibling_scores(page: np.ndarray, H: np.ndarray, sibs: list[TemplateFeatures]) -> dict[str, float]:
    """Decide between sibling leaves (identical except the MICR cheque number / transaction code).

    The page is warped into the (shared) template frame, the MICR band is aligned to the siblings' common
    glyphs by an exhaustive +-12 px shift search, and each sibling is scored by NCC of the ink restricted to
    the COLUMNS where the siblings' MICR bands differ - i.e. only the glyphs that tell them apart count.
    """
    h, w = sibs[0].image.shape
    warped = cv2.warpPerspective(page, np.linalg.inv(H), (w, h), flags=cv2.INTER_AREA, borderValue=255)
    x1, y1, x2, y2 = _zone_px(_profile_regions()["micr_line"], w, h, pad=0.01)
    tb = [_ink(s.image[y1:y2, x1:x2]) for s in sibs]
    common = np.mean(tb, axis=0)
    differ = np.zeros(tb[0].shape[1], bool)
    for i in range(len(tb)):
        for j in range(i + 1, len(tb)):
            differ |= np.abs(tb[i] - tb[j]).sum(axis=0) > 2
    differ = cv2.dilate(differ.astype(np.uint8)[None, :], np.ones((1, 9), np.uint8))[0].astype(bool)
    if not differ.any():
        return {s.template_id: 0.0 for s in sibs}
    m = 12
    big = _ink(warped[max(0, y1 - m):min(h, y2 + m), max(0, x1 - m):min(w, x2 + m)])
    oy, ox = y1 - max(0, y1 - m), x1 - max(0, x1 - m)
    best, by, bx = -2.0, oy, ox
    for dy in range(-m, m + 1):
        for dx in range(-m, m + 1):
            yy, xx = oy + dy, ox + dx
            if yy < 0 or xx < 0 or yy + common.shape[0] > big.shape[0] or xx + common.shape[1] > big.shape[1]:
                continue
            s = _ncc(big[yy:yy + common.shape[0], xx:xx + common.shape[1]], common)
            if s > best:
                best, by, bx = s, yy, xx
    pb = big[by:by + common.shape[0], bx:bx + common.shape[1]]
    return {s.template_id: round(_ncc(pb[:, differ], t[:, differ]), 4) for s, t in zip(sibs, tb)}


class PageMatch(BaseModel):
    page: int
    file: str
    template_id: str | None
    inliers: int
    runner_up: str | None
    runner_up_inliers: int
    runner_up_other_group: str | None
    runner_up_other_group_inliers: int
    sibling_ncc: dict[str, float]
    flags: list[str]


def match_pages(photos: Path, tpl_dir: Path, meta: list[dict]) -> list[PageMatch]:
    sift = cv2.SIFT_create(nfeatures=6000)
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    templates = load_templates(tpl_dir, meta, sift)
    out = []
    for path in sorted(photos.glob("page_*.jpg")):
        page_no = int(path.stem.split("_")[1])
        page = _read(path)
        kp_p, des_p = sift.detectAndCompute(page, None)
        scores = []
        for t in templates:
            n, H = _homography(t, list(kp_p), des_p, matcher)
            scores.append((n, t, H))
        scores.sort(key=lambda s: -s[0])
        best_n, best_t, best_H = scores[0]
        flags: list[str] = []
        other = next((s for s in scores if s[1].group != best_t.group), None)
        # siblings: same printed bank/account block; decide by the MICR band
        sib = [s[1] for s in scores if s[1].group == best_t.group]
        ncc = _micr_sibling_scores(page, best_H, sib) if best_H is not None else {}
        chosen = best_t.template_id
        if ncc:
            ranked = sorted(ncc.items(), key=lambda kv: -kv[1])
            chosen = ranked[0][0]
            if len(ranked) > 1 and ranked[0][1] - ranked[1][1] < MICR_MIN_GAP:
                flags.append(f"micr_ambiguous({ranked[0][0]} {ranked[0][1]:.3f} vs {ranked[1][0]} {ranked[1][1]:.3f})")
        chosen_n = next(s[0] for s in scores if s[1].template_id == chosen)
        runner = next(s for s in scores if s[1].template_id != chosen)
        if best_H is None or chosen_n < MIN_INLIERS:
            flags.append(f"low_inliers({chosen_n})")
        if other is not None and best_n < MIN_MARGIN * max(other[0], 1):
            flags.append(f"group_margin_low({best_n} vs {other[0]})")
        out.append(PageMatch(page=page_no, file=path.name, template_id=chosen if best_H is not None else None,
                             inliers=chosen_n, runner_up=runner[1].template_id, runner_up_inliers=runner[0],
                             runner_up_other_group=other[1].template_id if other else None,
                             runner_up_other_group_inliers=other[0] if other else 0, sibling_ncc=ncc, flags=flags))
        LOGGER.info("page %02d -> %s (%d inliers) %s", page_no, chosen, chosen_n, flags)
    by_tpl: dict[str, list[int]] = {}
    for m in out:
        if m.template_id:
            by_tpl.setdefault(m.template_id, []).append(m.page)
    for m in out:
        if m.template_id and len(by_tpl[m.template_id]) > 1:
            m.flags.append(f"shares_template_with_pages{[p for p in by_tpl[m.template_id] if p != m.page]}")
    return out


def match_table(matches: list[PageMatch], meta: list[dict]) -> str:
    lines = ["| page | template | inliers | runner-up (any) | inliers | best other cheque book | inliers | MICR NCC (siblings) | flags |",
             "|---|---|---|---|---|---|---|---|---|"]
    for m in matches:
        ncc = ", ".join(f"{k[-2:]}:{v:.2f}" for k, v in sorted(m.sibling_ncc.items(), key=lambda kv: -kv[1]))
        lines.append(f"| {m.page:02d} | {m.template_id} | {m.inliers} | {m.runner_up} | {m.runner_up_inliers} | "
                     f"{m.runner_up_other_group} | {m.runner_up_other_group_inliers} | {ncc} | {'; '.join(m.flags) or '—'} |")
    used = {m.template_id for m in matches}
    unused = [t["template_id"] for t in meta if t["template_id"] not in used]
    lines += ["", f"Templates with no page: {', '.join(unused) if unused else 'none'}"]
    return "\n".join(lines)


# ---------------------------------------------------------------- labels.csv
def fill_labels(csv_path: Path, matches: list[PageMatch], meta: list[dict]) -> dict:
    """Set photo_file per template from the matches; printed columns re-taken from templates.json.

    Handwritten / user columns (payee ... notes) are never touched. A template matched by several pages gets
    one row per page; a template with no page keeps an EMPTY photo_file (the loader skips it).
    """
    with open(csv_path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        cols = list(reader.fieldnames or [])
        rows = list(reader)
    by_tid = {r["template_id"]: r for r in rows}
    printed = ("bank_name", "ifsc", "account_number", "cheque_number", "micr_code", "micr_line")
    pages_for: dict[str, list[PageMatch]] = {}
    for m in matches:
        if m.template_id:
            pages_for.setdefault(m.template_id, []).append(m)
    out_rows = []
    for t in meta:
        tid = t["template_id"]
        base = dict(by_tid.get(tid, {c: "" for c in cols}))
        base["template_id"] = tid
        for c in printed:
            base[c] = t[c]
        ms = pages_for.get(tid, [])
        if not ms:
            base["photo_file"] = ""
            out_rows.append(base)
            continue
        for m in ms:  # match flags stay in matches.json / MATCHES.md; user columns (incl. notes) are untouched
            r = dict(base)
            r["photo_file"] = m.file
            out_rows.append(r)
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(out_rows)
    return {"rows": len(out_rows), "with_photo": sum(1 for r in out_rows if r["photo_file"]),
            "templates_without_page": [t["template_id"] for t in meta if t["template_id"] not in pages_for]}


# ---------------------------------------------------------------- review sheets
def review_sheets(photos: Path, tpl_dir: Path, matches: list[PageMatch], meta: list[dict], out_dir: Path) -> list[Path]:
    """Per page: date / payee / amount-words / figures regions (located via the template homography),
    enlarged and stacked, with the page's own full view at the top for context."""
    sift = cv2.SIFT_create(nfeatures=6000)
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    tf = {t.template_id: t for t in load_templates(tpl_dir, meta, sift)}
    regions = _profile_regions()
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("page_*.png"):
        old.unlink()
    written = []
    sheet_w = 1600
    for m in matches:
        colour = _read(photos / m.file, cv2.IMREAD_COLOR)
        gray = cv2.cvtColor(colour, cv2.COLOR_BGR2GRAY)
        panels = [_label(cv2.resize(colour, (sheet_w, round(colour.shape[0] * sheet_w / colour.shape[1]))), f"page {m.page:02d} -> {m.template_id}")]
        if m.template_id:
            t = tf[m.template_id]
            kp, des = sift.detectAndCompute(gray, None)
            _, H = _homography(t, list(kp), des, matcher)
            if H is not None:
                h, w = t.image.shape
                # rectify the page into the template frame, then crop the handwritten zones
                rect = cv2.warpPerspective(colour, np.linalg.inv(H), (w, h), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))
                tpl_colour = cv2.cvtColor(t.image, cv2.COLOR_GRAY2BGR)
                crops = [(z, rect, z) for z in REVIEW_ZONES]
                # match check: page MICR band above the matched template's MICR band (printed glyphs)
                crops += [("micr_line", rect, f"MICR page {m.page:02d}"), ("micr_line", tpl_colour, f"MICR {m.template_id} (template)")]
                for z, src, title in crops:
                    x1, y1, x2, y2 = _zone_px(regions[z], w, h, pad=0.012)
                    crop = src[y1:y2, x1:x2]
                    scale = min(sheet_w / crop.shape[1], 3.0)
                    crop = cv2.resize(crop, (round(crop.shape[1] * scale), round(crop.shape[0] * scale)), interpolation=cv2.INTER_CUBIC)
                    canvas = np.full((crop.shape[0], sheet_w, 3), 255, np.uint8)
                    canvas[:, :crop.shape[1]] = crop[:, :sheet_w]
                    panels.append(_label(canvas, title))
        sheet = np.vstack(panels)
        name = f"page_{m.page:02d}_{m.template_id or 'unmatched'}.png"
        cv2.imencode(".png", sheet)[1].tofile(str(out_dir / name))
        written.append(out_dir / name)
    return written


def _label(img: np.ndarray, text: str) -> np.ndarray:
    bar = np.full((44, img.shape[1], 3), 235, np.uint8)
    cv2.putText(bar, text, (10, 31), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (30, 30, 30), 2, cv2.LINE_AA)
    return np.vstack([bar, img, np.full((6, img.shape[1], 3), 255, np.uint8)])


# ---------------------------------------------------------------- CLI
def _meta() -> list[dict]:
    return json.loads((PRINTOUT / "templates.json").read_text(encoding="utf-8"))


def _load_matches() -> list[PageMatch]:
    return [PageMatch.model_validate(x) for x in json.loads((PRINTOUT / "matches.json").read_text(encoding="utf-8"))]


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["extract", "match", "labels", "review", "all"])
    ap.add_argument("--pdf", default=str(PRINTOUT / "filled_cheques.pdf"))
    args = ap.parse_args(argv)
    photos, tpl_dir, meta = PRINTOUT / "photos", PRINTOUT / "templates", _meta()
    if args.step in ("extract", "all"):
        rows = extract_pages(Path(args.pdf), photos)
        print(f"extracted {len(rows)} pages -> {photos}")
    if args.step in ("match", "all"):
        matches = match_pages(photos, tpl_dir, meta)
        (PRINTOUT / "matches.json").write_text(json.dumps([m.model_dump() for m in matches], indent=1), encoding="utf-8")
        table = match_table(matches, meta)
        (PRINTOUT / "MATCHES.md").write_text("# Printout page -> template matches\n\n" + table + "\n", encoding="utf-8")
        print(table)
    if args.step in ("labels", "all"):
        print(json.dumps(fill_labels(PRINTOUT / "labels.csv", _load_matches(), meta)))
    if args.step in ("review", "all"):
        n = review_sheets(photos, tpl_dir, _load_matches(), meta, PRINTOUT / "review")
        print(f"wrote {len(n)} review sheets -> {PRINTOUT / 'review'}")


if __name__ == "__main__":
    main()
