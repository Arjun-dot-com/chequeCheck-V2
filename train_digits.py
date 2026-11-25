"""Train the date-box digit CNN (fix sprint item 2).

    python train_digits.py --config config/digits.yaml

Training data (TRAIN handwriting fonts only — the held-out test fonts are never used):
  * MNIST train (inverted onto a light cell with box-border remnants + noise),
  * single digits rendered with the train handwriting fonts (slant/size/stroke/ink jitter, borders, noise, blur),
  * date-box cells cut from TRAIN-split synthetic cheques (8 boxes found by the production box finder).
Checkpoint selection: VAL-split cheque cells (train fonts). Reported only: TEST-split cheque cells (held-out
fonts) — per-digit accuracy and full 8-digit date accuracy. Registered with sha256 in models/registry.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import time
from pathlib import Path

import cv2
import numpy as np
import yaml
from PIL import Image

from cv_core.model_registry import ModelRegistry
from cv_core.readers.date import find_date_boxes
from cv_core.readers.digits import DIGIT_TASK, build_model, normalise_digit
from synth.fonts import available_handwriting
from synth.handwriting import HandParams, draw_hand_text

LOGGER = logging.getLogger("train_digits")
REPO = Path(__file__).resolve().parent


def _borders(cell: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    h, w = cell.shape[:2]
    col = int(rng.integers(20, 90))
    t = int(rng.integers(1, 3))
    for side in rng.choice(4, size=int(rng.integers(0, 3)), replace=False):
        if side == 0:
            cell[:t] = col
        elif side == 1:
            cell[-t:] = col
        elif side == 2:
            cell[:, :t] = col
        else:
            cell[:, -t:] = col
    return cell


def _noise(cell: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    out = cell.astype(np.float32) + rng.normal(0, rng.uniform(0, 12), cell.shape)
    if rng.random() < 0.4:
        out = cv2.GaussianBlur(out, (0, 0), rng.uniform(0.3, 1.0))
    return np.clip(out, 0, 255).astype(np.uint8)


def rendered_digits(fonts: dict[str, str], per: int, rng: np.random.Generator) -> tuple[list[np.ndarray], list[int]]:
    X, y = [], []
    for fam, path in fonts.items():
        for d in range(10):
            for _ in range(per):
                w, h = int(rng.integers(40, 56)), int(rng.integers(44, 60))
                img = Image.new("RGB", (w, h), tuple(int(v) for v in rng.integers(225, 256, 3)))
                p = HandParams(font_path=path, size_px=float(rng.uniform(0.55, 0.8) * h), color_rgb=tuple(int(v) for v in rng.integers(0, 90, 3)),
                               slant_deg=float(rng.uniform(-12, 18)), size_jitter=0.0, wobble_px=0.0, stroke_width=int(rng.random() < 0.3))
                draw_hand_text(img, str(d), w * rng.uniform(0.15, 0.35), h * rng.uniform(0.7, 0.85), p, rng)
                cell = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2GRAY)
                X.append(normalise_digit(_noise(_borders(cell, rng), rng)))
                y.append(d)
    return X, y


def mnist_digits(rng: np.random.Generator, train: bool) -> tuple[list[np.ndarray], list[int]]:
    from torchvision.datasets import MNIST

    ds = MNIST(str(REPO / "data" / "mnist"), train=train, download=True)
    X, y = [], []
    imgs, labels = ds.data.numpy(), ds.targets.numpy()
    for im, lab in zip(imgs, labels):
        s = int(rng.integers(34, 50))
        cell = np.full((s + 6, s), int(rng.integers(225, 256)), np.uint8)
        dig = cv2.resize(255 - im, (s - 6, s - 6), interpolation=cv2.INTER_AREA)
        cell[3:3 + s - 6, 3:3 + s - 6] = np.minimum(cell[3:3 + s - 6, 3:3 + s - 6], dig)
        X.append(normalise_digit(_noise(_borders(cell, rng), rng)))
        y.append(int(lab))
    return X, y


def cheque_cells(split: str, limit: int) -> tuple[list[np.ndarray], list[int], list[list[int]]]:
    """Cells from the production box finder on GT date regions; also returns per-cheque index groups."""
    root = REPO / "data" / "synth" / "v1" / split
    X, y, groups = [], [], []
    for line in list(open(root / "gt.jsonl", encoding="utf-8"))[:limit]:
        g = json.loads(line)
        img = cv2.imread(str(root / g["image_path"]))
        x1, y1, x2, y2 = (int(v) for v in g["boxes"]["date"][0])
        crop = img[max(0, y1 - 6):y2 + 6, max(0, x1 - 6):x2 + 6]
        cells = find_date_boxes(crop)
        if len(cells) != 8:
            continue
        digits = g["fields"]["date"]["text"]
        idx = []
        for (cx1, cy1, cx2, cy2), ch in zip(cells, digits):
            mx, my = max(1, (cx2 - cx1) // 10), max(1, (cy2 - cy1) // 10)
            idx.append(len(X))
            X.append(normalise_digit(crop[cy1 + my:cy2 - my, cx1 + mx:cx2 - mx]))
            y.append(int(ch))
        groups.append(idx)
    return X, y, groups


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config/digits.yaml")
    args = ap.parse_args(argv)
    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    scfg = yaml.safe_load((REPO / "config" / "synth.yaml").read_text(encoding="utf-8"))
    held = set(scfg["fonts"]["heldout_test"])
    train_fams = [f for f in scfg["fonts"]["handwriting"] if f not in held]
    fonts = available_handwriting(train_fams, REPO / scfg["fonts"]["dir"])
    assert not (set(fonts) & held), "test fonts must never be used for training"
    rng = np.random.default_rng(int(cfg["seed"]))
    t0 = time.time()

    Xr, yr = rendered_digits(fonts, int(cfg["rendered_per_font_digit"]), rng)
    Xm, ym = mnist_digits(rng, train=True)
    Xc, yc, _ = cheque_cells("train", int(cfg["train_split_cheques"]))
    Xv, yv, _ = cheque_cells("val", int(cfg["val_split_cheques"]))
    Xt, yt, gt_groups = cheque_cells("test", int(cfg["test_split_cheques"]))
    LOGGER.info("data: rendered %d (fonts %s), mnist %d, train cells %d, val cells %d, test cells %d (%.0fs)",
                len(Xr), sorted(fonts), len(Xm), len(Xc), len(Xv), len(Xt), time.time() - t0)

    import torch

    torch.manual_seed(int(cfg["seed"]))
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    Xtr = torch.from_numpy(np.stack(Xr + Xm + Xc)[:, None])
    ytr = torch.tensor(yr + ym + yc)
    model = build_model().to(dev)
    opt = torch.optim.AdamW(model.parameters(), lr=float(cfg["lr"]), weight_decay=1e-4)
    epochs = int(cfg["epochs"])
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=float(cfg["lr"]), total_steps=epochs * ((len(ytr) + int(cfg["batch_size"]) - 1) // int(cfg["batch_size"])))
    scaler = torch.amp.GradScaler("cuda", enabled=dev.type == "cuda")
    loss_fn = torch.nn.CrossEntropyLoss(label_smoothing=0.05)

    def predict(X: list[np.ndarray]) -> np.ndarray:
        model.eval()
        out = []
        with torch.inference_mode():
            for i in range(0, len(X), 2048):
                xb = torch.from_numpy(np.stack(X[i:i + 2048])[:, None]).to(dev)
                out.append(torch.softmax(model(xb).float(), 1).cpu().numpy())
        return np.concatenate(out) if out else np.zeros((0, 10))

    run_id = f"digits_{dt.datetime.now():%Y%m%d_%H%M%S}"
    run_dir = REPO / cfg["runs_dir"] / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    best, history = -1.0, []
    for ep in range(epochs):
        model.train()
        perm = torch.randperm(len(ytr))
        for i in range(0, len(perm), int(cfg["batch_size"])):
            b = perm[i:i + int(cfg["batch_size"])]
            xb, yb = Xtr[b].to(dev), ytr[b].to(dev)
            if torch.rand(1).item() < 0.5:  # small random shifts
                xb = torch.roll(xb, shifts=(int(torch.randint(-2, 3, (1,))), int(torch.randint(-2, 3, (1,)))), dims=(2, 3))
            opt.zero_grad(set_to_none=True)
            with torch.autocast(device_type=dev.type, enabled=dev.type == "cuda"):
                loss = loss_fn(model(xb), yb)
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
            sched.step()
        val_acc = float((predict(Xv).argmax(1) == np.array(yv)).mean())
        history.append({"epoch": ep + 1, "val_acc": round(val_acc, 4)})
        LOGGER.info("epoch %d val acc %.4f (%.0fs)", ep + 1, val_acc, time.time() - t0)
        if val_acc > best:
            best = val_acc
            torch.save({"model_state_dict": model.state_dict()}, run_dir / "best.pt")
        if (time.time() - t0) / 60 > float(cfg["time_budget_min"]):
            break
    model.load_state_dict(torch.load(run_dir / "best.pt", map_location=dev, weights_only=True)["model_state_dict"])
    pt = predict(Xt)
    test_digit_acc = float((pt.argmax(1) == np.array(yt)).mean())
    seq_ok = [all(pt[i].argmax() == yt[i] for i in grp) for grp in gt_groups]
    Xmt, ymt = mnist_digits(np.random.default_rng(1), train=False)
    mnist_acc = float((predict(Xmt).argmax(1) == np.array(ymt)).mean())
    metrics = {"run_id": run_id, "train_fonts": sorted(fonts), "heldout_test_fonts": sorted(held),
               "n_train": int(len(ytr)), "n_val_cells": len(yv), "n_test_cells": len(yt), "n_test_cheques": len(gt_groups),
               "val_digit_acc": round(best, 4), "test_digit_acc_heldout_fonts": round(test_digit_acc, 4),
               "test_full_date_acc_argmax": round(float(np.mean(seq_ok)), 4) if seq_ok else None,
               "mnist_test_acc": round(mnist_acc, 4), "history": history, "minutes": round((time.time() - t0) / 60, 1)}
    rep = REPO / cfg["reports_dir"] / run_id
    rep.mkdir(parents=True, exist_ok=True)
    (rep / "metrics.json").write_text(json.dumps(metrics, indent=1), encoding="utf-8")
    (rep / "report.md").write_text(
        f"# Date digit CNN — {run_id}\n\nTrained on MNIST + digits rendered with the TRAIN handwriting fonts {sorted(fonts)} + train-split "
        f"date-box cells. Never trained on the held-out test fonts {sorted(held)}.\n\n"
        f"- validation cells (train fonts): digit accuracy **{best:.4f}**\n"
        f"- test cells (held-out fonts, n={len(yt)} digits / {len(gt_groups)} cheques): digit accuracy **{test_digit_acc:.4f}**, "
        f"full 8-digit date (argmax, no calendar constraint) **{metrics['test_full_date_acc_argmax']}**\n"
        f"- MNIST test: {mnist_acc:.4f}\n- training time {metrics['minutes']} min\n", encoding="utf-8")
    reg = ModelRegistry(REPO / cfg["registry"])
    entry = reg.register(task=DIGIT_TASK, version=run_id, file_path=run_dir / "best.pt",
                         training_data_version=f"mnist+rendered({','.join(sorted(fonts))})+synth-train-cells",
                         eval_report_path=str((rep / "report.md").relative_to(REPO)).replace("\\", "/"),
                         metrics={"val_digit_acc": round(best, 4), "test_digit_acc": round(test_digit_acc, 4)},
                         params={"input": [28, 28], "train_config_version": cfg["version"]})
    if best >= float(cfg["activate_min_val_acc"]):
        reg.set_status(entry.id, "active")
    print(json.dumps({k: metrics[k] for k in ("run_id", "val_digit_acc", "test_digit_acc_heldout_fonts", "test_full_date_acc_argmax",
                                               "mnist_test_acc", "minutes")} | {"status": reg.get(entry.id).status}, indent=1))


if __name__ == "__main__":
    main()
