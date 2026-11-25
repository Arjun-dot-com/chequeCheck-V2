"""Train + evaluate the signature verifier (Siamese / SigNet-style, contrastive loss) on public data.

    python train_signature.py --config config/signature.yaml

Writer-independent split (test signers never seen in training). Thresholds are chosen on the
VALIDATION signers; FAR / FRR / EER / ROC are reported on the TEST signers only.
Outputs: models/signature/<run_id>/best.pt, reports/signature/<run_id>/{metrics.json,report.md,roc.png},
a registry entry (sha256) and the ``signature`` section of config/thresholds.yaml.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import time
from pathlib import Path

import numpy as np
import yaml

from cv_core.model_registry import ModelRegistry
from cv_core.signature.data import SigSample, load_any, make_pairs, writer_split
from cv_core.signature.preprocess import load_normalised
from cv_core.signature.verifier import SIGNATURE_TASK

LOGGER = logging.getLogger("train_signature")


def far_frr(dist: np.ndarray, labels: np.ndarray, t: float) -> tuple[float, float]:
    """FAR = share of impostor pairs (label 1) accepted (d <= t); FRR = share of genuine (label 0) rejected (d > t)."""
    imp, gen = dist[labels == 1], dist[labels == 0]
    far = float((imp <= t).mean()) if len(imp) else 0.0
    frr = float((gen > t).mean()) if len(gen) else 0.0
    return far, frr


def eer(dist: np.ndarray, labels: np.ndarray) -> tuple[float, float]:
    ts = np.unique(dist)
    best = (1.0, float(ts[0]) if len(ts) else 0.0)
    gap = 2.0
    for t in ts:
        far, frr = far_frr(dist, labels, float(t))
        if abs(far - frr) < gap:
            gap, best = abs(far - frr), ((far + frr) / 2, float(t))
    return best


def choose_thresholds(dist: np.ndarray, labels: np.ndarray, target_far: float, target_frr: float) -> tuple[float, float, dict]:
    """t_low = largest t with FAR(t) <= target_far; t_high = smallest t with FRR(t) <= target_frr."""
    ts = np.unique(dist)
    lows = [float(t) for t in ts if far_frr(dist, labels, float(t))[0] <= target_far]
    highs = [float(t) for t in ts if far_frr(dist, labels, float(t))[1] <= target_frr]
    t_low = max(lows) if lows else float(ts.min())
    t_high = min(highs) if highs else float(ts.max())
    note = "uncertain band between t_low and t_high"
    if t_low > t_high:  # well separated: no uncertain band; use the EER point for both
        _, t_eer = eer(dist, labels)
        t_low = t_high = t_eer
        note = "validation classes separated: t_low == t_high == EER threshold (no uncertain band)"
    return t_low, t_high, {"note": note}


def _distances(model, imgs: dict[str, np.ndarray], pairs: list, device, batch: int = 512) -> np.ndarray:  # noqa: ANN001
    import torch

    out = []
    model.eval()
    with torch.inference_mode():
        for i in range(0, len(pairs), batch):
            chunk = pairs[i:i + batch]
            a = torch.from_numpy(np.stack([imgs[p[0]] for p in chunk])[:, None]).to(device)
            b = torch.from_numpy(np.stack([imgs[p[1]] for p in chunk])[:, None]).to(device)
            with torch.autocast(device_type=device.type, enabled=device.type == "cuda"):
                ea, eb = model(a, b)
            out.append(torch.linalg.vector_norm(ea.float() - eb.float(), dim=1).cpu().numpy())
    return np.concatenate(out) if out else np.zeros(0)


def _augment(x, rng: np.random.Generator):  # noqa: ANN001, ANN202
    """Small random shifts (torch.roll) — cheap writer-agnostic jitter."""
    import torch

    dx, dy = int(rng.integers(-4, 5)), int(rng.integers(-4, 5))
    return torch.roll(x, shifts=(dy, dx), dims=(2, 3))


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config/signature.yaml")
    ap.add_argument("--epochs", type=int)
    ap.add_argument("--no-activate", action="store_true")
    args = ap.parse_args(argv)
    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    if args.epochs:
        cfg["epochs"] = args.epochs

    samples: list[SigSample] = load_any(cfg["data_roots"])
    if not samples:
        raise SystemExit("No signature data found. See scripts/get_signature_data.md (SG-01 stays not_checked).")
    datasets = sorted({s.dataset for s in samples})
    split = writer_split(samples, int(cfg["seed"]), cfg["split"]["frac_val"], cfg["split"]["frac_test"])
    assert not (set(split["train"]) & set(split["test"])) and not (set(split["val"]) & set(split["test"]))
    LOGGER.info("%d images, %d writers (%s); train/val/test writers %d/%d/%d", len(samples), len({s.writer for s in samples}),
                datasets, len(split["train"]), len(split["val"]), len(split["test"]))

    t0 = time.time()
    imgs = {s.path: load_normalised(s.path) for s in samples}
    LOGGER.info("preprocessed images in %.1fs", time.time() - t0)

    import torch

    from cv_core.snn_model import ContrastiveLoss, SiameseNetwork

    torch.manual_seed(int(cfg["seed"]))
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = SiameseNetwork().to(device)
    loss_fn = ContrastiveLoss(margin=float(cfg["margin"]))
    opt = torch.optim.Adam(model.parameters(), lr=float(cfg["lr"]), weight_decay=float(cfg["weight_decay"]))
    scaler = torch.amp.GradScaler("cuda", enabled=device.type == "cuda")
    val_pairs = make_pairs(samples, split["val"], np.random.default_rng(1), int(cfg["max_genuine_pairs_per_writer"]))
    test_pairs = make_pairs(samples, split["test"], np.random.default_rng(2), int(cfg["max_genuine_pairs_per_writer"]))

    run_id = f"sig_{dt.datetime.now():%Y%m%d_%H%M%S}_{'+'.join(datasets)}"
    run_dir = Path(cfg["runs_dir"]) / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    best_eer, best_epoch, history = 1.0, -1, []
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats()
    for epoch in range(int(cfg["epochs"])):
        model.train()
        rng = np.random.default_rng(int(cfg["seed"]) + epoch)
        pairs = make_pairs(samples, split["train"], rng, int(cfg["max_genuine_pairs_per_writer"]))
        losses = []
        for i in range(0, len(pairs), int(cfg["batch_size"])):
            chunk = pairs[i:i + int(cfg["batch_size"])]
            a = _augment(torch.from_numpy(np.stack([imgs[p[0]] for p in chunk])[:, None]).to(device), rng)
            b = _augment(torch.from_numpy(np.stack([imgs[p[1]] for p in chunk])[:, None]).to(device), rng)
            y = torch.tensor([p[2] for p in chunk], dtype=torch.float32, device=device)
            opt.zero_grad(set_to_none=True)
            with torch.autocast(device_type=device.type, enabled=device.type == "cuda"):
                ea, eb = model(a, b)
            loss = loss_fn(ea.float(), eb.float(), y)
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
            losses.append(float(loss.item()))
        d_val = _distances(model, imgs, val_pairs, device)
        y_val = np.array([p[2] for p in val_pairs])
        v_eer, _ = eer(d_val, y_val)
        history.append({"epoch": epoch + 1, "loss": round(float(np.mean(losses)), 5), "val_eer": round(v_eer, 4)})
        LOGGER.info("epoch %d loss %.4f val EER %.4f (%d pairs, %.0fs)", epoch + 1, np.mean(losses), v_eer, len(pairs), time.time() - t0)
        if v_eer < best_eer:
            best_eer, best_epoch = v_eer, epoch + 1
            torch.save({"model_state_dict": model.state_dict()}, run_dir / "best.pt")
        if epoch + 1 - best_epoch >= int(cfg["patience"]) or (time.time() - t0) / 60 > float(cfg["time_budget_min"]):
            LOGGER.info("stopping (patience/time budget)")
            break
    train_minutes = (time.time() - t0) / 60
    vram = round(torch.cuda.max_memory_allocated() / 2**20, 1) if device.type == "cuda" else None

    # ---- thresholds on VALIDATION signers, metrics on TEST signers
    model.load_state_dict(torch.load(run_dir / "best.pt", map_location=device, weights_only=True)["model_state_dict"])
    d_val, y_val = _distances(model, imgs, val_pairs, device), np.array([p[2] for p in val_pairs])
    t_low, t_high, tnote = choose_thresholds(d_val, y_val, float(cfg["target_far_accept"]), float(cfg["target_frr_reject"]))
    d_te, y_te = _distances(model, imgs, test_pairs, device), np.array([p[2] for p in test_pairs])
    kinds = np.array([p[3] for p in test_pairs])
    te_eer, te_eer_t = eer(d_te, y_te)
    far_lo, frr_lo = far_frr(d_te, y_te, t_low)
    far_hi, frr_hi = far_frr(d_te, y_te, t_high)

    def bands(mask: np.ndarray) -> dict[str, float]:
        d = d_te[mask]
        return {"match": round(float((d <= t_low).mean()), 4), "uncertain": round(float(((d > t_low) & (d <= t_high)).mean()), 4),
                "mismatch": round(float((d > t_high).mean()), 4), "n": int(mask.sum())}

    by_kind_eer = {k: round(eer(d_te[(kinds == k) | (kinds == "genuine")], y_te[(kinds == k) | (kinds == "genuine")])[0], 4)
                   for k in ("skilled_forgery", "other_writer") if (kinds == k).any()}
    roc = []
    for t in np.linspace(float(d_te.min()), float(d_te.max()), 200):
        far, frr = far_frr(d_te, y_te, float(t))
        roc.append((far, 1 - frr))
    auc = float(np.trapezoid([r[1] for r in sorted(roc)], [r[0] for r in sorted(roc)]))
    metrics = {
        "run_id": run_id, "datasets": datasets, "writers": {k: len(v) for k, v in split.items()},
        "pairs": {"val": len(val_pairs), "test": len(test_pairs)}, "best_epoch": best_epoch, "history": history,
        "train_minutes": round(train_minutes, 1), "vram_peak_mb": vram,
        "test": {"eer": round(te_eer, 4), "eer_threshold": round(te_eer_t, 4), "roc_auc": round(auc, 4),
                 "eer_by_impostor_type": by_kind_eer,
                 "at_t_low": {"far": round(far_lo, 4), "frr": round(frr_lo, 4)}, "at_t_high": {"far": round(far_hi, 4), "frr": round(frr_hi, 4)},
                 "bands_genuine": bands(y_te == 0), "bands_skilled_forgery": bands(kinds == "skilled_forgery"),
                 "bands_other_writer": bands(kinds == "other_writer")},
        "thresholds": {"t_low": round(t_low, 5), "t_high": round(t_high, 5), "chosen_on": "validation signers",
                       "target_far_accept": cfg["target_far_accept"], "target_frr_reject": cfg["target_frr_reject"], **tnote},
    }
    rep = Path(cfg["reports_dir"]) / run_id
    rep.mkdir(parents=True, exist_ok=True)
    (rep / "metrics.json").write_text(json.dumps(metrics, indent=1), encoding="utf-8")
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots(figsize=(5, 5))
        r = sorted(roc)
        ax.plot([x[0] for x in r], [x[1] for x in r], label=f"test signers (AUC {auc:.3f}, EER {te_eer:.3f})")
        ax.plot([0, 1], [0, 1], "--", color="grey", linewidth=0.8)
        ax.set_xlabel("FAR (impostor accepted)")
        ax.set_ylabel("1 - FRR (genuine accepted)")
        ax.set_title("Signature verifier ROC (writer-independent test)")
        ax.legend(loc="lower right")
        fig.tight_layout()
        fig.savefig(rep / "roc.png", dpi=120)
    except Exception:  # noqa: BLE001 - plot is optional
        LOGGER.exception("ROC plot failed")
    t = metrics["test"]
    (rep / "report.md").write_text("\n".join([
        f"# Signature verifier — {run_id}", "",
        f"Data: {', '.join(datasets)} — writer-independent split (writers train/val/test: "
        f"{metrics['writers']['train']}/{metrics['writers']['val']}/{metrics['writers']['test']}). "
        "Thresholds chosen on validation signers; all numbers below are on the TEST signers only.", "",
        f"- **EER {t['eer']:.3f}** (threshold {t['eer_threshold']:.3f}), ROC AUC {t['roc_auc']:.3f}; EER by impostor type: {t['eer_by_impostor_type']}",
        f"- **t_low = {t_low:.4f}** (accept at/below): test FAR {far_lo:.3f}, FRR {frr_lo:.3f}",
        f"- **t_high = {t_high:.4f}** (reject above): test FAR {far_hi:.3f}, FRR {frr_hi:.3f}",
        f"- band shares — genuine: {t['bands_genuine']}; skilled forgeries: {t['bands_skilled_forgery']}; other writers: {t['bands_other_writer']}",
        f"- training: best epoch {best_epoch}, {metrics['train_minutes']} min, VRAM peak {vram} MB", "",
        "This is a visual-similarity model measured on a public dataset. It is not a forensic or legal",
        "signature examination; performance on cheque crops from other pens/scanners may differ.",
    ]) + "\n", encoding="utf-8")

    reg = ModelRegistry(cfg["registry"])
    entry = reg.register(task=SIGNATURE_TASK, version=run_id, file_path=run_dir / "best.pt",
                         training_data_version=f"{'+'.join(datasets)}:writers={len({s.writer for s in samples})}:seed={cfg['seed']}",
                         eval_report_path=str(rep / "report.md").replace("\\", "/"),
                         metrics={"test_eer": t["eer"], "t_low": round(t_low, 5), "t_high": round(t_high, 5)},
                         params={"input": [105, 105], "margin": cfg["margin"], "train_config_version": cfg["version"]})
    th_path = Path(cfg["thresholds_file"])
    doc = yaml.safe_load(th_path.read_text(encoding="utf-8")) or {}
    doc["signature"] = {"t_low": round(t_low, 5), "t_high": round(t_high, 5), "calibration": "calibrated (public dataset)",
                        "run_id": run_id, "dataset": "+".join(datasets)}
    th_path.write_text("# Generated by calibrate_thresholds.py (fields) and train_signature.py (signature).\n"
                       + yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    if not args.no_activate and t["eer"] <= float(cfg["activate_max_test_eer"]):
        reg.set_status(entry.id, "active")
    print(json.dumps({"run_id": run_id, "test_eer": t["eer"], "t_low": t_low, "t_high": t_high,
                      "status": reg.get(entry.id).status, "minutes": metrics["train_minutes"]}, indent=1))


if __name__ == "__main__":
    main()
