"""Train the 9-class cheque field detector (YOLOv8) on the synthetic dataset, evaluate it on
the held-out-font test split, register it, and (if it passes the gate) make it active.

    python train_detector.py --config config/detector.yaml
    python train_detector.py --config config/detector.yaml --epochs 2 --model yolov8n.pt   # quick check

Outputs: models/detector/<run_id>/ (Ultralytics run, weights), reports/detector/<run_id>/
(metrics.json, report.md, PR/confusion plots), and an entry in models/registry.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import shutil
from pathlib import Path

import yaml

from cv_core.field_detector import DETECTOR_TASK, FIELD_CLASSES
from cv_core.model_registry import ModelRegistry

LOGGER = logging.getLogger("train_detector")


def load_config(path: str | Path) -> dict:
    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if "version" not in cfg:
        raise ValueError(f"{path}: config must carry a version string")
    return cfg


def ensure_pretrained(name: str, pretrained_dir: Path) -> Path:
    from ultralytics.utils.downloads import attempt_download_asset

    pretrained_dir.mkdir(parents=True, exist_ok=True)
    dest = pretrained_dir / name
    if not dest.is_file():
        attempt_download_asset(str(dest))
    if not dest.is_file():
        raise FileNotFoundError(f"could not obtain pretrained weights {name} -> {dest}")
    return dest


def training_data_version(data_yaml: Path) -> str:
    manifest = data_yaml.parent / "manifest.json"
    if not manifest.is_file():
        return f"unknown:{data_yaml}"
    m = json.loads(manifest.read_text(encoding="utf-8"))
    c = m.get("counts", {})
    return f"{m.get('config_version')}/seed{m.get('seed')}/n{c.get('train')}-{c.get('val')}-{c.get('test')}"


def check_dataset(data_yaml: Path) -> None:
    d = yaml.safe_load(data_yaml.read_text(encoding="utf-8"))
    names = [d["names"][i] for i in range(len(d["names"]))]
    if tuple(names) != FIELD_CLASSES:
        raise ValueError(f"dataset classes {names} != {list(FIELD_CLASSES)}")


def _is_oom(exc: BaseException) -> bool:
    import torch

    return isinstance(exc, torch.cuda.OutOfMemoryError) or "out of memory" in str(exc).lower()


def train(cfg: dict, run_id: str, model_name: str, batch: int | float) -> Path:
    from ultralytics import YOLO

    weights = ensure_pretrained(model_name, Path(cfg["pretrained_dir"]))
    model = YOLO(str(weights))
    kwargs = dict(
        data=str(Path(cfg["data"]).resolve()), imgsz=cfg["imgsz"], epochs=cfg["epochs"], patience=cfg["patience"],
        batch=batch, seed=cfg["seed"], deterministic=cfg["deterministic"], amp=cfg["amp"], workers=cfg["workers"],
        cache=cfg["cache"], project=str(Path(cfg["runs_dir"]).resolve()), name=run_id, exist_ok=False,
        plots=True, verbose=False, **cfg.get("augment", {}),
    )
    if cfg.get("time_hours"):
        kwargs["time"] = float(cfg["time_hours"])
    model.train(**kwargs)
    best = Path(cfg["runs_dir"]) / run_id / "weights" / "best.pt"
    if not best.is_file():
        raise FileNotFoundError(f"training finished without {best}")
    return best


def evaluate_test(cfg: dict, weights: Path, run_id: str) -> dict:
    """Per-class P/R/mAP on the TEST split (held-out handwriting fonts)."""
    from ultralytics import YOLO

    out_dir = Path(cfg["reports_dir"]) / run_id
    model = YOLO(str(weights))
    m = model.val(data=str(Path(cfg["data"]).resolve()), split="test", imgsz=cfg["imgsz"], batch=8,
                  project=str(out_dir.parent.resolve()), name=out_dir.name, exist_ok=True, plots=True, verbose=False)
    box = m.box
    per_class: dict[str, dict[str, float]] = {}
    for i, ci in enumerate(box.ap_class_index):
        name = FIELD_CLASSES[int(ci)]
        per_class[name] = {"precision": round(float(box.p[i]), 4), "recall": round(float(box.r[i]), 4),
                           "mAP50": round(float(box.ap50[i]), 4), "mAP50_95": round(float(box.ap[i]), 4)}
    result = {
        "run_id": run_id, "split": "test", "note": "synthetic test split; handwriting fonts held out from train/val",
        "weights": str(weights), "imgsz": cfg["imgsz"],
        "mAP50": round(float(box.map50), 4), "mAP50_95": round(float(box.map), 4),
        "precision": round(float(box.mp), 4), "recall": round(float(box.mr), 4),
        "per_class": per_class, "speed_ms_per_image": {k: round(float(v), 2) for k, v in m.speed.items()},
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "metrics.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    lines = [
        f"# Field detector evaluation — {run_id}", "",
        "Split: **synthetic test** (handwriting fonts held out from train/val). Synthetic-only result: "
        "it does not show performance on real cheques (see the printout/public contact sheets).", "",
        f"- overall mAP50 **{result['mAP50']:.3f}**, mAP50-95 **{result['mAP50_95']:.3f}**, "
        f"P {result['precision']:.3f}, R {result['recall']:.3f}", "",
        "| class | precision | recall | mAP50 | mAP50-95 |", "|---|---:|---:|---:|---:|",
    ]
    for name in FIELD_CLASSES:
        pc = per_class.get(name)
        lines.append(f"| {name} | " + (" | ".join(f"{pc[k]:.3f}" for k in ("precision", "recall", "mAP50", "mAP50_95"))
                                       if pc else "n/a | n/a | n/a | n/a") + " |")
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return result


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config/detector.yaml")
    ap.add_argument("--model", help="override base model (e.g. yolov8n.pt)")
    ap.add_argument("--epochs", type=int)
    ap.add_argument("--time-hours", type=float)
    ap.add_argument("--no-activate", action="store_true")
    ap.add_argument("--fraction", type=float, help="train on this fraction of the train split (smoke tests)")
    ap.add_argument("--registry", help="override registry path (smoke tests)")
    ap.add_argument("--finalize-run", help="skip training: evaluate + register an existing run dir "
                                           "(e.g. an interrupted or deliberately stopped run) using its weights/best.pt")
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    if args.fraction:
        cfg.setdefault("augment", {})["fraction"] = args.fraction
    if args.registry:
        cfg["registry"] = args.registry
    if args.epochs:
        cfg["epochs"] = args.epochs
    if args.time_hours:
        cfg["time_hours"] = args.time_hours
    data_yaml = Path(cfg["data"])
    check_dataset(data_yaml)

    model_name = args.model or cfg["model"]
    run_id = f"det_{dt.datetime.now():%Y%m%d_%H%M%S}_{Path(model_name).stem}"
    stopped_note = ""
    if args.finalize_run:
        run_dir = Path(args.finalize_run)
        run_id = run_dir.name
        best = run_dir / "weights" / "best.pt"
        if not best.is_file():
            raise SystemExit(f"{best} not found")
        model_name = f"{run_id.rsplit('_', 1)[-1]}.pt"
        stopped_note = "; finalized from a stopped run (see results.csv for epochs completed)"
    else:
        best = None
    try:
        if best is None:
            best = train(cfg, run_id, model_name, cfg["batch"])
    except Exception as exc:  # noqa: BLE001 - only OOM is retried
        if not _is_oom(exc) or model_name == cfg["fallback_model"]:
            raise
        LOGGER.warning("CUDA OOM with %s — retrying with %s batch=%s", model_name, cfg["fallback_model"], cfg["fallback_batch"])
        import torch

        torch.cuda.empty_cache()
        shutil.rmtree(Path(cfg["runs_dir"]) / run_id, ignore_errors=True)
        model_name = cfg["fallback_model"]
        run_id = f"det_{dt.datetime.now():%Y%m%d_%H%M%S}_{Path(model_name).stem}"
        best = train(cfg, run_id, model_name, cfg["fallback_batch"])

    result = evaluate_test(cfg, best, run_id)
    reg = ModelRegistry(cfg["registry"])
    entry = reg.register(
        task=DETECTOR_TASK, version=run_id, file_path=best, training_data_version=training_data_version(data_yaml),
        eval_report_path=str(Path(cfg["reports_dir"]) / run_id / "report.md").replace("\\", "/"),
        metrics={"test_mAP50": result["mAP50"], "test_mAP50_95": result["mAP50_95"]},
        params={"imgsz": cfg["imgsz"], "base_model": model_name, "classes": list(FIELD_CLASSES),
                "train_config_version": cfg["version"], "seed": cfg["seed"]},
        notes="trained on synthetic data only; test = held-out handwriting fonts" + stopped_note,
    )
    if not args.no_activate and result["mAP50"] >= float(cfg["activate_min_map50"]):
        reg.set_status(entry.id, "active")
        LOGGER.info("activated %s (test mAP50 %.3f)", entry.id, result["mAP50"])
    else:
        LOGGER.warning("%s left as candidate (test mAP50 %.3f, gate %.2f)", entry.id, result["mAP50"], cfg["activate_min_map50"])
    print(json.dumps({"run_id": run_id, "model": model_name, "mAP50": result["mAP50"], "mAP50_95": result["mAP50_95"],
                      "status": reg.get(entry.id).status}, indent=1))


if __name__ == "__main__":
    main()
