"""Generate the synthetic CTS-2010-style cheque dataset.

    python -m synth.generate --config config/synth.yaml                 # full (4000/500/500)
    python -m synth.generate --config config/synth.yaml --n-train 200   # smoke test

Outputs (under ``output_dir``)::

    {train,val,test}/images/*.jpg, {split}/labels/*.txt (YOLO), {split}/gt.jsonl
    dataset.yaml, bank_seed.json, ref_signatures/*.png, manifest.json

Determinism: every image is generated from ``SeedSequence([seed, split, index])``
so output is identical for the same config/seed regardless of worker count.
The test split uses only HELD-OUT handwriting fonts.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import math
import os
import shutil
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import yaml
from PIL import Image
from pydantic import BaseModel

from .augment import augment
from .fonts import (
    available_handwriting,
    available_printed_pairs,
    first_loadable,
    first_with_glyph,
)
from .handwriting import SignatureStyle, render_reference_signature, sample_signature_style
from .micr import MicrFields, MicrFonts, resolve_micr_fonts
from .names import (
    BRANCH_AREAS,
    CITIES,
    FICTIONAL_BANKS,
    make_account_number,
    make_ifsc,
    sample_payee,
    sample_person_name,
)
from .numwords import (
    amount_to_figures,
    amount_to_words,
    sample_amount_paise,
    sample_figure_style,
    sample_word_style,
)
from .render import ChequeSpec, HandwrittenContent, PrintedStyle, render_cheque
from .schema import (
    YOLO_CLASSES,
    AccountRecord,
    BankSeed,
    ChequeGT,
    ChequeIssueRecord,
    FieldGT,
    PositivePayEntry,
    SignatoryRecord,
)

LOGGER = logging.getLogger("synth.generate")
SPLITS: tuple[str, ...] = ("train", "val", "test")
SPLIT_INDEX = {"train": 0, "val": 1, "test": 2, "printout": 3}
BANK_COLORS: tuple[tuple[int, int, int], ...] = (
    (20, 70, 140), (140, 30, 40), (20, 110, 80), (110, 50, 130), (180, 90, 20),
    (30, 100, 120), (90, 90, 30), (160, 40, 100), (40, 60, 90), (120, 70, 40),
)


class Assets(BaseModel):
    hand_fonts: dict[str, str]  # family -> path
    printed_pairs: list[tuple[str, str]]
    rupee_font: str | None
    micr: MicrFonts


class Account(BaseModel):
    """Internal account plan (superset of the exported AccountRecord)."""

    record: AccountRecord
    bank_index: int
    city: str
    state: str
    branch_area: str
    printed: PrintedStyle
    pantograph_seed: int
    signature_styles: list[SignatureStyle]
    signatory_inks: list[tuple[int, int, int]]


class ChequeTask(BaseModel):
    split: str
    index: int
    seed: int
    account: Account
    cheque_number: str
    signatory_index: int
    font_pool: list[str]
    out_dir: str


# ----------------------------------------------------------------------------- config


def load_config(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    if "version" not in cfg:
        raise ValueError(f"{path}: config must carry a version string")
    return cfg


def resolve_assets(cfg: dict) -> Assets:
    fonts_dir = Path(cfg["fonts"]["dir"])
    hand = available_handwriting(cfg["fonts"]["handwriting"], fonts_dir)
    if not hand:
        raise RuntimeError("No handwriting fonts available — run `python -m synth.download_fonts` first.")
    pairs = available_printed_pairs(cfg["fonts"]["printed_pairs"], fonts_dir)
    if not pairs:
        LOGGER.warning("No printed fonts loaded — using Pillow's built-in font (flagged printed_font=builtin).")
    rupee = first_with_glyph(cfg["fonts"]["rupee_candidates"], "₹", fonts_dir)
    if rupee is None:
        LOGGER.warning("No font with the Rupee glyph found — printing 'Rs.' instead (flag rupee_symbol=text_fallback).")
    mc = cfg["micr"]
    micr = resolve_micr_fonts(
        mc,
        first_loadable(mc.get("fallback_font_candidates", []), fonts_dir),
        first_with_glyph(mc.get("fallback_symbol_font_candidates", []), "⑆", fonts_dir),
    )
    return Assets(hand_fonts=hand, printed_pairs=pairs, rupee_font=rupee, micr=micr)


def font_pools(cfg: dict, assets: Assets) -> dict[str, list[str]]:
    held = [f for f in cfg["fonts"]["heldout_test"] if f in assets.hand_fonts]
    seen = [f for f in assets.hand_fonts if f not in cfg["fonts"]["heldout_test"]]
    if not held or not seen:
        raise RuntimeError(f"Need >=1 held-out and >=1 train font; got held={held} seen={seen}")
    return {"train": seen, "val": seen, "test": held}


def _rng(*keys: int) -> np.random.Generator:
    return np.random.default_rng(np.random.SeedSequence(list(keys)))


def _ink(cfg: dict, rng: np.random.Generator) -> tuple[int, int, int]:
    hc = cfg["handwriting"]
    palette = hc["ink_colors_bgr"]["blue" if rng.random() < hc["p_blue"] else "black"]
    b, g, r = palette[int(rng.integers(len(palette)))]
    jitter = rng.integers(-12, 13, size=3)
    return (int(np.clip(r + jitter[0], 0, 255)), int(np.clip(g + jitter[1], 0, 255)), int(np.clip(b + jitter[2], 0, 255)))


# ----------------------------------------------------------------------------- planning


def plan_accounts(cfg: dict, assets: Assets, split: str, n_cheques: int, pool: list[str]) -> list[Account]:
    seed = int(cfg["seed"])
    bc = cfg["bank"]
    n_acc = max(1, math.ceil(n_cheques * float(bc["accounts_per_split_ratio"])))
    accounts: list[Account] = []
    for a in range(n_acc):
        rng = _rng(seed, SPLIT_INDEX[split], 1_000_000 + a)
        bank_i = int(rng.integers(len(FICTIONAL_BANKS)))
        bank = FICTIONAL_BANKS[bank_i]
        city, state, city_code = CITIES[int(rng.integers(len(CITIES)))]
        area = BRANCH_AREAS[int(rng.integers(len(BRANCH_AREAS)))]
        ifsc = make_ifsc(bank, rng)
        micr_code = f"{city_code}{bank.micr_bank_code}{int(rng.integers(1, 1000)):03d}"
        acc_no = make_account_number(rng)
        acc_type = "savings" if rng.random() < 0.65 else "current"
        n_sig = 2 if rng.random() < float(bc["p_two_signatories"]) else 1
        holders = [sample_person_name(rng) for _ in range(n_sig)]
        styles: list[SignatureStyle] = []
        inks: list[tuple[int, int, int]] = []
        sigs: list[SignatoryRecord] = []
        for k, name in enumerate(holders):
            fam = pool[int(rng.integers(len(pool)))]
            sid = f"{split}_sig_{a:05d}_{k}"
            styles.append(sample_signature_style(rng, sid, name, fam, assets.hand_fonts[fam]))
            inks.append(_ink(cfg, rng))
            n_ref = int(bc["ref_signatures_per_signatory"])
            sigs.append(SignatoryRecord(
                signatory_id=sid, name=name, signature_font=fam,
                ref_signatures=[f"ref_signatures/{sid}_{r}.png" for r in range(n_ref)],
            ))
        leaves = int(rng.choice(bc["cheque_book_leaves"]))
        start = int(rng.integers(1, 999_999 - leaves))
        balance_rupees = int(math.exp(rng.uniform(math.log(1_000), math.log(50_00_000))))
        if assets.printed_pairs:
            reg, bold = assets.printed_pairs[bank_i % len(assets.printed_pairs)]
            family = Path(reg).stem
        else:
            reg = bold = None
            family = "builtin"
        color = BANK_COLORS[bank_i % len(BANK_COLORS)]
        tint = tuple(int(c + (255 - c) * 0.35) for c in color)
        record = AccountRecord(
            account_id=f"{split}_acc_{a:05d}", split=split, account_number=acc_no, account_type=acc_type,
            ifsc=ifsc, micr_code=micr_code, bank_name=bank.name, branch=f"{area}, {city}",
            holders=holders, signatories=sigs, signing_rule="any_one" if n_sig == 1 or rng.random() < 0.7 else "jointly",
            cheque_book_start=f"{start:06d}", cheque_book_end=f"{start + leaves - 1:06d}",
            balance_paise=balance_rupees * 100,
        )
        accounts.append(Account(
            record=record, bank_index=bank_i, city=city, state=state, branch_area=area,
            printed=PrintedStyle(regular_path=reg, bold_path=bold, family=family, rupee_font_path=assets.rupee_font,
                                 bank_color=color, tint_color=tint),  # type: ignore[arg-type]
            pantograph_seed=int(rng.integers(2**31)), signature_styles=styles, signatory_inks=inks,
        ))
    return accounts


def plan_cheques(cfg: dict, split: str, n: int, accounts: list[Account], pool: list[str], out_dir: Path) -> list[ChequeTask]:
    rng = _rng(int(cfg["seed"]), SPLIT_INDEX[split], 2_000_000)
    used: dict[int, int] = {}
    tasks: list[ChequeTask] = []
    for i in range(n):
        a = i if i < len(accounts) else int(rng.integers(len(accounts)))  # every account used at least once
        acc = accounts[a]
        k = used.get(a, 0)
        used[a] = k + 1
        start = int(acc.record.cheque_book_start)
        end = int(acc.record.cheque_book_end)
        number = start + (k % (end - start + 1))
        tasks.append(ChequeTask(
            split=split, index=i, seed=int(cfg["seed"]), account=acc, cheque_number=f"{number:06d}",
            signatory_index=int(rng.integers(len(acc.signature_styles))), font_pool=pool, out_dir=str(out_dir),
        ))
    return tasks


# ----------------------------------------------------------------------------- rendering one cheque


def _date_in_range(cfg: dict, rng: np.random.Generator) -> dt.date:
    start = dt.date.fromisoformat(cfg["dates"]["start"])
    end = dt.date.fromisoformat(cfg["dates"]["end"])
    return start + dt.timedelta(days=int(rng.integers(0, (end - start).days + 1)))


def _to_yolo(box: tuple[float, float, float, float], w: int, h: int) -> str:
    x1, y1, x2, y2 = box
    return f"{(x1 + x2) / 2 / w:.6f} {(y1 + y2) / 2 / h:.6f} {(x2 - x1) / w:.6f} {(y2 - y1) / h:.6f}"


def render_task(task: ChequeTask, cfg: dict, assets: Assets) -> dict:
    """Render, augment and save one cheque. Returns {gt, issue, positive_pay}."""
    rng = _rng(task.seed, SPLIT_INDEX[task.split], task.index)
    acc = task.account
    rec = acc.record
    hc, ev = cfg["handwriting"], cfg["events"]

    amount_paise = sample_amount_paise(rng, int(cfg["amount"]["min_rupees"]), int(cfg["amount"]["max_rupees"]), float(cfg["amount"]["p_paise"]))
    word_style = sample_word_style(rng)
    words = amount_to_words(amount_paise, word_style)
    figure_style = sample_figure_style(rng)
    figures = amount_to_figures(amount_paise, figure_style)
    payee = sample_payee(rng)
    date = _date_in_range(cfg, rng)

    writer = task.font_pool[int(rng.integers(len(task.font_pool)))]
    roles = ("payee", "words", "figures", "date", "crossing")
    fonts: dict[str, tuple[str, str]] = {}
    for role in roles:
        fam = writer if rng.random() > 0.15 else task.font_pool[int(rng.integers(len(task.font_pool)))]
        fonts[role] = (fam, assets.hand_fonts[fam])
    sig_style = acc.signature_styles[task.signatory_index]
    ink = acc.signatory_inks[task.signatory_index] if rng.random() < 0.7 else _ink(cfg, rng)
    params = {
        "size_factor": float(rng.uniform(0.85, 1.12)),
        "slant": float(rng.uniform(*hc["slant_deg"])),
        "slant_jitter": float(hc["slant_char_jitter_deg"]),
        "size_jitter": float(hc["size_jitter"]),
        "wobble": float(hc["baseline_wobble_px"]) * float(rng.uniform(0.5, 1.5)),
        "stroke": float(rng.choice(hc["stroke_width"], p=[0.7, 0.3]) if len(hc["stroke_width"]) == 2 else hc["stroke_width"][0]),
    }
    crossing = bool(rng.random() < ev["p_crossing"])
    hand = HandwrittenContent(
        payee=payee, words=words, figures=figures, date=date, fonts=fonts, ink_rgb=ink, signature=sig_style,
        strike_bearer=bool(rng.random() < ev["p_strike_bearer"]), crossing=crossing,
        crossing_text=("A/C PAYEE" if rng.random() < 0.7 else "A/c Payee only") if crossing and rng.random() < ev["p_crossing_text"] else None,
        words_force_break=bool(rng.random() < ev["p_words_two_lines"]), params=params,
    )
    micr = MicrFields(
        cheque_number=task.cheque_number, micr_code=rec.micr_code,
        account_short=rec.account_number[-6:], txn_code=str(rng.choice(cfg["micr"]["txn_codes"])),
    )
    spec = ChequeSpec(
        bank=FICTIONAL_BANKS[acc.bank_index], branch=acc.branch_area, city=acc.city, state=acc.state,
        ifsc=rec.ifsc, account_number=rec.account_number, account_type=rec.account_type, holders=rec.holders,
        micr=micr, micr_fonts=assets.micr, printed=acc.printed, pantograph_seed=acc.pantograph_seed,
        specimen_mark=bool(cfg["render"].get("specimen_mark", True)), hand=hand,
    )
    ppm = float(cfg["render"]["px_per_mm"])
    result = render_cheque(spec, ppm, rng)
    bgr = cv2.cvtColor(np.asarray(result.image), cv2.COLOR_RGB2BGR)
    boxes_f = {k: tuple(float(v) for v in b) for k, b in result.boxes.items()}
    out_img, out_boxes, quad, aug = augment(bgr, boxes_f, cfg["augment"], rng)
    quality = int(aug.get("jpeg_quality", cfg["render"]["jpeg_quality_default"]))

    image_id = f"{task.split}_{task.index:05d}"
    split_dir = Path(task.out_dir) / task.split
    ok, buf = cv2.imencode(".jpg", out_img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError(f"JPEG encode failed for {image_id}")
    (split_dir / "images" / f"{image_id}.jpg").write_bytes(buf.tobytes())
    h, w = out_img.shape[:2]
    lines = [f"{YOLO_CLASSES.index(c)} {_to_yolo(out_boxes[c], w, h)}" for c in YOLO_CLASSES if c in out_boxes]
    (split_dir / "labels" / f"{image_id}.txt").write_text("\n".join(lines) + ("\n" if lines else ""), encoding="ascii")

    bank_text = f"{spec.bank.name}\n{acc.branch_area} Branch, {acc.city}, {acc.state}"
    fields = {
        "bank_block": FieldGT(text=bank_text, normalised={"bank_name": spec.bank.name}, font=acc.printed.family),
        "ifsc": FieldGT(text=rec.ifsc, normalised={"ifsc": rec.ifsc}, font=acc.printed.family),
        "account_number": FieldGT(text=rec.account_number, normalised={"account_number": rec.account_number}, font=acc.printed.family),
        "payee": FieldGT(text=payee, normalised={"payee": " ".join(payee.split()).upper()}, font=fonts["payee"][0], handwritten=True),
        "amount_words": FieldGT(text=" ".join(result.words_lines), normalised={"amount_paise": amount_paise},
                                font=fonts["words"][0], handwritten=True,
                                meta={"lines": result.words_lines, "style": word_style.model_dump()}),
        "amount_figures": FieldGT(text=figures, normalised={"amount_paise": amount_paise}, font=fonts["figures"][0],
                                  handwritten=True, meta={"style": figure_style}),
        "date": FieldGT(text=date.strftime("%d%m%Y"), normalised={"date_iso": date.isoformat()}, font=fonts["date"][0], handwritten=True),
        "signature": FieldGT(text=None, normalised={"signatory_id": sig_style.signatory_id}, font=sig_style.font_family,
                             handwritten=True, meta={"mode": sig_style.mode, "display_text": sig_style.display_text}),
        "micr_line": FieldGT(text=micr.text(), normalised={
            "cheque_number": micr.cheque_number, "micr_code": micr.micr_code,
            "account_short": micr.account_short, "txn_code": micr.txn_code}, font=assets.micr.mode),
    }
    gt = ChequeGT(
        image_id=image_id, image_path=f"images/{image_id}.jpg", group="synthetic", split=task.split,
        image_width=w, image_height=h, fields=fields,
        boxes={k: [[round(v, 2) for v in b]] for k, b in out_boxes.items()},
        cheque_quad=[[round(x, 2), round(y, 2)] for x, y in quad],
        signatory_id=sig_style.signatory_id, account_id=rec.account_id,
        fonts={**{r: f for r, (f, _) in fonts.items()}, "signature": sig_style.font_family, "printed": acc.printed.family,
               "micr": assets.micr.mode},
        flags={**result.flags, "printed_font": acc.printed.family, "words_lines": len(result.words_lines)},
        augmentation={**aug, "saved_jpeg_quality": quality},
        generator={"config_version": cfg["version"], "seed": task.seed, "split": task.split, "index": task.index},
    )
    pos_pay = None
    if rng.random() < float(cfg["bank"]["p_positive_pay"]):
        pos_pay = PositivePayEntry(cheque_number=task.cheque_number, amount_paise=amount_paise, payee=payee, date_iso=date.isoformat()).model_dump()
    issue = ChequeIssueRecord(image_id=image_id, split=task.split, account_id=rec.account_id, cheque_number=task.cheque_number,
                              signatory_id=sig_style.signatory_id, amount_paise=amount_paise)
    return {"gt": gt.model_dump(mode="json"), "issue": issue.model_dump(), "positive_pay": pos_pay, "account_id": rec.account_id}


def render_ref_signatures(acc: Account, cfg: dict, out_dir: str) -> int:
    """Reference specimens: same signatory style, different samples (different seeds)."""
    ppm = float(cfg["render"]["px_per_mm"])
    size = (int(60 * ppm), int(20 * ppm))
    n = 0
    for k, (style, sig) in enumerate(zip(acc.signature_styles, acc.record.signatories)):
        for r, rel in enumerate(sig.ref_signatures):
            rng = _rng(int(cfg["seed"]), SPLIT_INDEX[acc.record.split], 3_000_000 + int(acc.record.account_id.rsplit("_", 1)[1]), k, r)
            img = render_reference_signature(style, size, acc.signatory_inks[k], rng)
            img.save(Path(out_dir) / rel)
            n += 1
    return n


# ----------------------------------------------------------------------------- worker plumbing

_W_CFG: dict | None = None
_W_ASSETS: Assets | None = None


def _init_worker(cfg: dict, assets_json: str) -> None:
    global _W_CFG, _W_ASSETS
    _W_CFG = cfg
    _W_ASSETS = Assets.model_validate_json(assets_json)
    cv2.setNumThreads(1)


def _work_cheque(task_json: str) -> dict:
    assert _W_CFG is not None and _W_ASSETS is not None
    return render_task(ChequeTask.model_validate_json(task_json), _W_CFG, _W_ASSETS)


def _work_refs(args: tuple[str, str]) -> int:
    assert _W_CFG is not None
    acc_json, out_dir = args
    return render_ref_signatures(Account.model_validate_json(acc_json), _W_CFG, out_dir)


def _map(fn, items: list, workers: int, cfg: dict, assets: Assets) -> list:  # noqa: ANN001
    if workers <= 1:
        _init_worker(cfg, assets.model_dump_json())
        return [fn(it) for it in items]
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=(cfg, assets.model_dump_json())) as ex:
        return list(ex.map(fn, items, chunksize=max(1, len(items) // (workers * 8))))


# ----------------------------------------------------------------------------- main


def generate(cfg: dict, counts: dict[str, int], out_dir: Path, workers: int) -> dict:
    assets = resolve_assets(cfg)
    pools = font_pools(cfg, assets)
    out_dir.mkdir(parents=True, exist_ok=True)
    for sub in (*SPLITS, "ref_signatures"):
        shutil.rmtree(out_dir / sub, ignore_errors=True)
    (out_dir / "ref_signatures").mkdir()

    all_accounts: list[Account] = []
    all_issues: list[dict] = []
    pos_pay: dict[str, list[dict]] = {}
    for split in SPLITS:
        n = counts[split]
        (out_dir / split / "images").mkdir(parents=True)
        (out_dir / split / "labels").mkdir(parents=True)
        if n <= 0:
            (out_dir / split / "gt.jsonl").write_text("", encoding="utf-8")
            continue
        accounts = plan_accounts(cfg, assets, split, n, pools[split])
        tasks = plan_cheques(cfg, split, n, accounts, pools[split], out_dir)
        LOGGER.info("rendering %s: %d cheques, %d accounts, fonts=%s", split, n, len(accounts), pools[split])
        results = _map(_work_cheque, [t.model_dump_json() for t in tasks], workers, cfg, assets)
        _map(_work_refs, [(a.model_dump_json(), str(out_dir)) for a in accounts], workers, cfg, assets)
        with open(out_dir / split / "gt.jsonl", "w", encoding="utf-8", newline="\n") as fh:
            for r in results:
                fh.write(json.dumps(r["gt"], ensure_ascii=False, sort_keys=True) + "\n")
                all_issues.append(r["issue"])
                if r["positive_pay"]:
                    pos_pay.setdefault(r["account_id"], []).append(r["positive_pay"])
        all_accounts.extend(accounts)

    records = []
    for acc in all_accounts:
        rec = acc.record.model_copy(update={"positive_pay": [PositivePayEntry(**p) for p in pos_pay.get(acc.record.account_id, [])]})
        records.append(rec)
    seed_doc = BankSeed(version="bank-seed-1.0.0", generator_config_version=cfg["version"], accounts=records,
                        cheques=[ChequeIssueRecord(**i) for i in all_issues])
    (out_dir / "bank_seed.json").write_text(seed_doc.model_dump_json(indent=1), encoding="utf-8")

    dataset_yaml = {
        "path": str(out_dir.resolve()).replace("\\", "/"),
        "train": "train/images", "val": "val/images", "test": "test/images",
        "names": {i: n for i, n in enumerate(YOLO_CLASSES)},
    }
    (out_dir / "dataset.yaml").write_text(
        f"# generated by synth.generate (config {cfg['version']})\n" + yaml.safe_dump(dataset_yaml, sort_keys=False), encoding="utf-8")
    manifest = {
        "config_version": cfg["version"], "seed": cfg["seed"], "counts": counts, "font_pools": pools,
        "heldout_test_fonts": pools["test"], "micr_font": assets.micr.mode,
        "rupee_font": assets.rupee_font, "printed_pairs": assets.printed_pairs, "classes": list(YOLO_CLASSES),
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description="Generate synthetic CTS-2010-style cheques")
    ap.add_argument("--config", default="config/synth.yaml")
    ap.add_argument("--n-train", type=int)
    ap.add_argument("--n-val", type=int)
    ap.add_argument("--n-test", type=int)
    ap.add_argument("--out", help="output dir (default: config output_dir)")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--workers", type=int, help="0 = auto")
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    if args.seed is not None:
        cfg["seed"] = args.seed
    counts = {s: int(cfg["splits"][s]) for s in SPLITS}
    if args.n_train is not None:
        counts["train"] = args.n_train
        # Smoke-test convenience: if only --n-train is given, keep the configured split ratios.
        if args.n_val is None:
            counts["val"] = max(1, round(args.n_train * cfg["splits"]["val"] / cfg["splits"]["train"]))
        if args.n_test is None:
            counts["test"] = max(1, round(args.n_train * cfg["splits"]["test"] / cfg["splits"]["train"]))
    if args.n_val is not None:
        counts["val"] = args.n_val
    if args.n_test is not None:
        counts["test"] = args.n_test
    workers = args.workers if args.workers is not None else int(cfg.get("workers", 0))
    if workers <= 0:
        workers = max(1, (os.cpu_count() or 2) - 1)
    out_dir = Path(args.out or cfg["output_dir"])
    manifest = generate(cfg, counts, out_dir, workers)
    print(json.dumps({"out": str(out_dir), **{k: manifest[k] for k in ("counts", "micr_font", "heldout_test_fonts")}}, indent=1))


if __name__ == "__main__":
    main()
