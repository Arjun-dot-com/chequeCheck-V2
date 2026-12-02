"""Fine-tune the field detector on CTS-2010 + IDRBT (Phase 6). Supersedes train_detector_shared.py (Phase 5, split v1).

    python train_detector_multiformat.py --build-data      # data/detector_multiformat (YOLO layout) + manifest
    python train_detector_multiformat.py --train           # fine-tune from the ACTIVE detector -> registry CANDIDATE
    python -m eval.model_eval --weights <best.pt> --tag <run_id> --register-metrics field_detector:<run_id>
    python -m eval.model_eval --compare existing <run_id>   # applies the activation rule below

Why retrain (measurable justification): Phase 5's shared detector learned frame-wide Axis amount_figures boxes from
assistant-generated labels (idrbt-regions-1.0.0) and lost 3 IDRBT figures reads. Phase 6 fixed the label generator
(idrbt-regions-1.1.0, checked on TRAIN leaves only) and the split (v2: held-out writers never seen in either role).
The recipe is IDENTICAL to Phase 5 so any change is attributable to labels + split.

Data - everything goes through dataio loaders; the script refuses any sample from a test split:
  train: synthetic TRAIN (first --n-synth) + IDRBT v2 TRAIN minus the IDRBT val leaves, IDRBT oversampled x--idrbt-repeat
  val  : synthetic VAL (first 200) + every 7th IDRBT v2 TRAIN leaf (held out from training; used only for checkpointing)
IDRBT boxes: human box if one exists in the annotation store, else the assistant-generated box (provenance recorded).
Synthetic boxes: generator ground truth. Augmentation: mild scale/translate/HSV, low mosaic, no flips (text has a
direction), no rotation beyond the deskew the pipeline already does.

ACTIVATION RULE (fixed before any result was seen) - the candidate replaces the active detector only if ALL hold:
  1. CTS-2010 synthetic test: every class recall@0.5 >= active - 0.005 and median IoU >= active - 0.01
  2. CTS-2010 printout test: amount_words and amount_figures exact >= active; silent errors not higher
  3. IDRBT v2 test: amount_words exact >= active AND amount_figures exact >= active, silent errors (all fields) not
     higher, and words or figures STRICTLY higher (otherwise there is no measurable gain to justify a model change)
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import shutil
from pathlib import Path

import cv2

REPO = Path(__file__).resolve().parent
OUT = REPO / "data" / "detector_multiformat"
RECIPE = {"epochs": 15, "imgsz": 1024, "batch": 4, "workers": 4, "amp": True, "seed": 20261202, "deterministic": True,
          "lr0": 0.002, "lrf": 0.1, "warmup_epochs": 1, "patience": 6, "fliplr": 0.0, "flipud": 0.0, "degrees": 0.0,
          "mosaic": 0.3, "close_mosaic": 4, "scale": 0.3, "translate": 0.1, "hsv_h": 0.015, "hsv_s": 0.5, "hsv_v": 0.4}


def _yolo_line(cls_idx: int, box: list[float], w: int, h: int) -> str:
    x1, y1, x2, y2 = (max(0.0, box[0]), max(0.0, box[1]), min(float(w), box[2]), min(float(h), box[3]))
    return f"{cls_idx} {(x1 + x2) / 2 / w:.6f} {(y1 + y2) / 2 / h:.6f} {(x2 - x1) / w:.6f} {(y2 - y1) / h:.6f}"


def _labels(sample, classes: list[str], w: int, h: int) -> tuple[list[str], dict]:  # noqa: ANN001
    lines, prov = [], {}
    for f in classes:
        b = sample.best_box(f)
        if b is None:
            continue
        lines.append(_yolo_line(classes.index(f), b.box, w, h))
        prov[f] = b.provenance.source
    return lines, prov


def build_data(n_synth: int, idrbt_repeat: int) -> dict:
    from cv_core.field_detector import FIELD_CLASSES
    from dataio import load

    classes = list(FIELD_CLASSES)
    if OUT.exists():
        shutil.rmtree(OUT)
    for sp in ("train", "val"):
        (OUT / "images" / sp).mkdir(parents=True)
        (OUT / "labels" / sp).mkdir(parents=True)
    syn_tr, syn_va = load("cts2010_synthetic", "train")[:n_synth], load("cts2010_synthetic", "val")[:200]
    idr = load("idrbt", "train")
    for s in syn_tr + syn_va + idr:  # hard guard: no evaluation image may ever enter training data
        if s.split == "test":
            raise RuntimeError(f"test sample {s.sample_id} reached the training data builder")
    idr_val = {s.sample_id for s in idr[::7]}
    entries, prov_count = [], {}
    h = hashlib.sha256()
    jobs = [(s, "train", 1) for s in syn_tr] + [(s, "val", 1) for s in syn_va] + \
           [(s, "val" if s.sample_id in idr_val else "train", 1 if s.sample_id in idr_val else idrbt_repeat) for s in idr]
    for s, sp, reps in jobs:
        img = cv2.imread(str(REPO / s.image_path))
        ih, iw = img.shape[:2]
        lines, prov = _labels(s, classes, iw, ih)
        for f, src in prov.items():
            prov_count[f"{s.dataset}:{src}"] = prov_count.get(f"{s.dataset}:{src}", 0) + 1
        stem = s.sample_id.replace("/", "__").replace(" ", "_").rsplit(".", 1)[0]
        text = "\n".join(lines) + "\n"
        h.update(f"{s.sample_id}|{sp}|{reps}|{text}".encode())
        for k in range(reps):
            nm = f"{stem}_{k}" if reps > 1 else stem
            if s.dataset == "cts2010_synthetic":
                shutil.copy(REPO / s.image_path, OUT / "images" / sp / f"{nm}.jpg")
            else:
                cv2.imwrite(str(OUT / "images" / sp / f"{nm}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
            (OUT / "labels" / sp / f"{nm}.txt").write_text(text, encoding="utf-8")
        entries.append({"sample_id": s.sample_id, "dataset": s.dataset, "dataset_version": s.dataset_version, "role": sp, "repeat": reps})
    (OUT / "dataset.yaml").write_text(
        f"path: {OUT.as_posix()}\ntrain: images/train\nval: images/val\nnames:\n" + "".join(f"  {i}: {c}\n" for i, c in enumerate(classes)),
        encoding="utf-8")
    counts = {f"{d}:{r}": sum(1 for e in entries if e["dataset"] == d and e["role"] == r)
              for d in ("cts2010_synthetic", "idrbt") for r in ("train", "val")}
    manifest = {"dataset_version": f"detmix-{h.hexdigest()[:12]}", "built_at": dt.datetime.now().isoformat(timespec="seconds"),
                "counts_unique": counts, "idrbt_repeat": idrbt_repeat,
                "source_versions": sorted({e["dataset_version"] for e in entries}), "box_label_sources": prov_count,
                "entries": entries}
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(manifest["dataset_version"], counts, prov_count)
    return manifest


def train() -> None:
    from ultralytics import YOLO

    from cv_core.field_detector import DETECTOR_TASK
    from cv_core.model_registry import ModelRegistry, hardware_info

    man = json.loads((OUT / "manifest.json").read_text(encoding="utf-8"))
    reg = ModelRegistry(REPO / "models" / "registry.json")
    base = reg.get_active(DETECTOR_TASK)
    run_id = f"det_multi_{dt.datetime.now():%Y%m%d_%H%M%S}"
    hw = {"recorded": True, **hardware_info()}
    model = YOLO(str(reg.verified_path(base)))
    model.train(data=str(OUT / "dataset.yaml"), project=str(REPO / "models" / "detector"), name=run_id, exist_ok=False,
                verbose=False, **RECIPE)
    best = REPO / "models" / "detector" / run_id / "weights" / "best.pt"
    import ultralytics

    entry = reg.register(
        task=DETECTOR_TASK, version=run_id, file_path=best, training_data_version=man["dataset_version"],
        eval_report_path="docs/PHASE6_TRAINING.md",
        params={"imgsz": RECIPE["imgsz"], "base_model": base.id, "epochs": RECIPE["epochs"], "classes": list(base.params.get("classes", []))},
        notes="Phase 6 multi-format detector (CTS-2010 + IDRBT, split v2, regions 1.1.0). Candidate until the activation rule passes.",
        name="Multi-format field detector (CTS-2010 + IDRBT)",
        architecture=f"YOLOv8s object detector (ultralytics {ultralytics.__version__}), 9 field classes, fine-tuned from {base.id}",
        training_datasets=[{"dataset": k.split(":")[0], "role": k.split(":")[1], "n_unique": v} for k, v in man["counts_unique"].items()],
        dataset_version=man["dataset_version"],
        training_config={**RECIPE, "base": base.id, "idrbt_repeat": man["idrbt_repeat"], "source_versions": man["source_versions"],
                         "box_label_sources": man["box_label_sources"]},
        hardware=hw,
        known_limitations=["IDRBT boxes used for training are assistant-generated (no human boxes yet)",
                           "IDRBT train has 53 leaves after holding out val; 3 of 4 IDRBT layouts have 1 original writer each",
                           "detection accuracy on IDRBT cannot be measured until human boxes exist"])
    print("registered candidate", entry.id, best)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build-data", action="store_true")
    ap.add_argument("--train", action="store_true")
    ap.add_argument("--n-synth", type=int, default=1200)
    ap.add_argument("--idrbt-repeat", type=int, default=6)
    a = ap.parse_args()
    if a.build_data:
        build_data(a.n_synth, a.idrbt_repeat)
    if a.train:
        train()


if __name__ == "__main__":
    main()
