"""Fine-tune ONE shared field detector on CTS-2010 synthetic + IDRBT leaves (Phase 5, option A).

    python train_detector_shared.py --build-data          # data/detector_mixed (YOLO layout)
    python train_detector_shared.py --train [--epochs 15]  # fine-tune from the ACTIVE detector; registered as CANDIDATE

Data (no test images ever):
  train : synthetic TRAIN split (first --n-synth) + IDRBT train split (eval/idrbt_fields.idrbt_split) minus 10 val leaves,
          IDRBT oversampled --idrbt-repeat times so 61 real leaves are not drowned by synthetic ones
  val   : synthetic VAL split (first 200) + 10 IDRBT train-split leaves
IDRBT boxes are the SEMI-AUTOMATIC ones (datasets/idrbt/annotations/boxes.json; assistant-generated, visually checked).
The result is registered as a CANDIDATE. It becomes active only if the benchmarks justify it (see reports/detection).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
from pathlib import Path

import cv2

REPO = Path(__file__).resolve().parent
OUT = REPO / "data" / "detector_mixed"
SYN = REPO / "data" / "synth" / "v1"


def _yolo_line(cls_idx: int, box: list[float], w: int, h: int) -> str:
    x1, y1, x2, y2 = box
    return f"{cls_idx} {(x1 + x2) / 2 / w:.6f} {(y1 + y2) / 2 / h:.6f} {(x2 - x1) / w:.6f} {(y2 - y1) / h:.6f}"


def build_data(n_synth: int, idrbt_repeat: int) -> dict:
    from cv_core.field_detector import FIELD_CLASSES
    from eval.idrbt_fields import idrbt_split

    if OUT.exists():
        shutil.rmtree(OUT)
    for sp in ("train", "val"):
        (OUT / "images" / sp).mkdir(parents=True)
        (OUT / "labels" / sp).mkdir(parents=True)
    counts = {"train_synth": 0, "train_idrbt_unique": 0, "train_idrbt_with_repeats": 0, "val_synth": 0, "val_idrbt": 0}
    # synthetic: images + existing YOLO labels from the generator
    for sp, src, n in (("train", "train", n_synth), ("val", "val", 200)):
        for g in [json.loads(x) for x in open(SYN / src / "gt.jsonl", encoding="utf-8")][:n]:
            name = Path(g["image_path"]).name
            shutil.copy(SYN / src / "images" / name, OUT / "images" / sp / name)
            shutil.copy(SYN / src / "labels" / (Path(name).stem + ".txt"), OUT / "labels" / sp / (Path(name).stem + ".txt"))
            counts[f"{sp}_synth"] += 1
    boxes = json.loads((REPO / "datasets" / "idrbt" / "annotations" / "boxes.json").read_text(encoding="utf-8"))
    train_rows = idrbt_split()["train"]
    val_rows = train_rows[::7][:10]  # 10 leaves spread across banks, held out from training
    val_names = {r["image_file"] for r in val_rows}
    for r in train_rows:
        img = cv2.imread(str(REPO / "datasets" / "idrbt" / "images" / r["image_file"]))
        h, w = img.shape[:2]
        lines = [_yolo_line(FIELD_CLASSES.index(c), b, w, h) for c, b in boxes[r["image_file"]]["boxes"].items()]
        stem = "idrbt_" + r["cheque_no"]
        sp = "val" if r["image_file"] in val_names else "train"
        reps = 1 if sp == "val" else idrbt_repeat
        for k in range(reps):
            nm = f"{stem}_{k}" if reps > 1 else stem
            cv2.imwrite(str(OUT / "images" / sp / f"{nm}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
            (OUT / "labels" / sp / f"{nm}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        if sp == "val":
            counts["val_idrbt"] += 1
        else:
            counts["train_idrbt_unique"] += 1
            counts["train_idrbt_with_repeats"] += reps
    (OUT / "dataset.yaml").write_text(
        f"path: {OUT.as_posix()}\ntrain: images/train\nval: images/val\nnames:\n" + "".join(f"  {i}: {c}\n" for i, c in enumerate(FIELD_CLASSES)),
        encoding="utf-8")
    (OUT / "manifest.json").write_text(json.dumps({"counts": counts, "idrbt_val": sorted(val_names),
                                                   "idrbt_boxes": "assistant-generated semi-automatic (eval/idrbt_boxes.py)"}, indent=1),
                                       encoding="utf-8")
    print(counts)
    return counts


def train(epochs: int) -> None:
    from ultralytics import YOLO

    from cv_core.field_detector import DETECTOR_TASK
    from cv_core.model_registry import ModelRegistry

    reg = ModelRegistry(REPO / "models" / "registry.json")
    base = reg.get_active(DETECTOR_TASK)
    run_id = f"det_shared_{dt.datetime.now():%Y%m%d_%H%M%S}"
    model = YOLO(str(reg.verified_path(base)))
    model.train(data=str(OUT / "dataset.yaml"), epochs=epochs, imgsz=1024, batch=4, workers=4, amp=True, seed=20261202,
                deterministic=True, project=str(REPO / "models" / "detector"), name=run_id, exist_ok=False,
                lr0=0.002, lrf=0.1, warmup_epochs=1, patience=6, fliplr=0.0, flipud=0.0, degrees=0.0,
                mosaic=0.3, close_mosaic=4, scale=0.3, translate=0.1, hsv_h=0.015, hsv_s=0.5, hsv_v=0.4, verbose=False)
    best = REPO / "models" / "detector" / run_id / "weights" / "best.pt"
    entry = reg.register(task=DETECTOR_TASK, version=run_id, file_path=best,
                         training_data_version="synthetic train (first n) + IDRBT train split (semi-automatic boxes); see data/detector_mixed/manifest.json",
                         eval_report_path="reports/detection/REPORT.md",
                         params={"imgsz": 1024, "base_model": base.id, "epochs": epochs,
                                 "classes": list(base.params.get("classes", []))},
                         notes="Phase 5 shared detector (CTS-2010 synthetic + IDRBT). Registered as candidate; activate only if benchmarks justify.")
    print("registered candidate", entry.id, best)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build-data", action="store_true")
    ap.add_argument("--train", action="store_true")
    ap.add_argument("--n-synth", type=int, default=1200)
    ap.add_argument("--idrbt-repeat", type=int, default=6)
    ap.add_argument("--epochs", type=int, default=15)
    a = ap.parse_args()
    if a.build_data:
        build_data(a.n_synth, a.idrbt_repeat)
    if a.train:
        train(a.epochs)


if __name__ == "__main__":
    main()
