"""One-off (Phase 6): add model-card fields to registry entries created before registry-1.1.0.

    venv\\Scripts\\python scripts\\backfill_model_cards.py

Only facts documented in the training scripts / reports / this project's history are written. What was not recorded at
training time (notably hardware for the 2026-11-25 models) is stated as NOT RECORDED rather than guessed.
Idempotent: fields that are already filled are left alone. sha256 and file paths are never touched.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from cv_core.model_registry import REGISTRY_SCHEMA_VERSION, JsonBackend  # noqa: E402

NOT_RECORDED = {"recorded": False, "note": "hardware was not recorded at training time"}
PHASE5_HW = {"recorded": True, "gpu": "NVIDIA GeForce RTX 4050 Laptop GPU", "gpu_mem_gb": 6.0, "ram_gb": 15.7,
             "os": "Windows 11", "torch": "2.14.0+cu130", "note": "recorded from the training session log (Phase 5)"}

CARDS: dict[str, dict] = {
    "field_detector:det_20261125_145801_yolov8s": {
        "name": "CTS-2010 field detector (synthetic)", "architecture": "YOLOv8s object detector (ultralytics), 9 field classes, imgsz 1024",
        "training_datasets": [{"dataset": "cts2010_synthetic", "version": "synth-1.0.0/seed20261125", "split": "train", "n": 4000},
                              {"dataset": "cts2010_synthetic", "version": "synth-1.0.0/seed20261125", "split": "val", "n": 500}],
        "dataset_version": "synth-1.0.0/seed20261125/n4000-500-500",
        "training_config": {"base": "yolov8s.pt (COCO-pretrained)", "imgsz": 1024, "seed": 20261125, "config": "detector-train-1.0.0",
                            "note": "finalised from a stopped run; epochs completed are in results.csv"},
        "hardware": NOT_RECORDED,
        "known_limitations": ["trained on synthetic CTS-2010 leaves only",
                              "on real IDRBT leaves: 28 template-fallback detections over 40 test-split leaves (v1 split, Phase 5)"]},
    "signature_verifier:sig_20261125_191926_cedar": {
        "name": "Signature verifier (CEDAR, first run)", "architecture": "Siamese CNN (SigNet-style), contrastive loss, 105x105 input",
        "training_datasets": [{"dataset": "CEDAR signatures", "version": "cedar:writers=55:seed=20261125", "split": "writer-independent train"}],
        "dataset_version": "cedar:writers=55:seed=20261125", "training_config": {"config": "signature-train-1.0.0", "margin": 1.0},
        "hardware": NOT_RECORDED,
        "known_limitations": ["superseded by sig_20261125_192107_cedar", "public Western signature data; not validated on cheque signatures"]},
    "signature_verifier:sig_20261125_192107_cedar": {
        "name": "Signature verifier (CEDAR)", "architecture": "Siamese CNN (SigNet-style), contrastive loss, 105x105 input",
        "training_datasets": [{"dataset": "CEDAR signatures", "version": "cedar:writers=55:seed=20261125", "split": "writer-independent train"}],
        "dataset_version": "cedar:writers=55:seed=20261125", "training_config": {"config": "signature-train-1.0.0", "margin": 1.0},
        "hardware": NOT_RECORDED,
        "known_limitations": ["test EER 0.218 on CEDAR held-out signers", "not validated on cheque signatures; IDRBT has no signer-identity labels"]},
    "date_digit_cnn:digits_20261125_231155": {
        "name": "Date-box digit CNN", "architecture": "small CNN digit classifier, 28x28 input, 10 classes",
        "training_datasets": [{"dataset": "MNIST", "split": "train"},
                              {"dataset": "rendered digits", "version": "train handwriting fonts only"},
                              {"dataset": "cts2010_synthetic", "version": "synth-1.0.0/seed20261125", "split": "train", "note": "date-box cells"}],
        "dataset_version": "mnist+rendered(train fonts)+synth-train-cells", "training_config": {"config": "digits-train-1.0.0"},
        "hardware": NOT_RECORDED,
        "known_limitations": ["no real-cheque date transcriptions to evaluate on (IDRBT dates are not transcribed in the source)"]},
    "format_identifier:format-index-20261202": {
        "name": "Cheque format identifier", "architecture": "nearest-neighbour index of printed-header edge fingerprints (no neural network)",
        "training_datasets": [{"dataset": "idrbt", "note": "first 2 leaves per bank as references"},
                              {"dataset": "cts2010_synthetic", "split": "train", "note": "first 3 leaves per bank as references"}],
        "dataset_version": "references listed in the .npz meta", "training_config": {"min_similarity": 0.6, "min_margin": 0.125},
        "hardware": {"recorded": True, "note": "CPU only; no training"},
        "known_limitations": ["IDRBT references are leaves 083654/083655, 100828/100829, 120611/120612, 309061/309062; "
                              "exclude them when measuring format accuracy",
                              "unknown layouts are reported as unknown, never forced to CTS-2010"]},
    "field_detector:det_shared_20261202_195734": {
        "name": "Shared field detector v1 (CTS-2010 + IDRBT)", "architecture": "YOLOv8s object detector (ultralytics 8.4), 9 field classes, imgsz 1024",
        "training_datasets": [{"dataset": "cts2010_synthetic", "version": "synth-1.0.0/seed20261125", "split": "train", "n": 1200},
                              {"dataset": "idrbt", "version": "boxes idrbt-regions-1.0.0, split v1", "split": "train", "n": 62, "repeat": 6}],
        "dataset_version": "data/detector_mixed manifest (Phase 5, split v1)",
        "training_config": {"base": "field_detector:det_20261125_145801_yolov8s", "epochs": 15, "imgsz": 1024, "batch": 4, "lr0": 0.002,
                            "lrf": 0.1, "mosaic": 0.3, "close_mosaic": 4, "flips": False, "seed": 20261202},
        "hardware": PHASE5_HW,
        "known_limitations": ["NOT activated: IDRBT amount_figures exact fell 6/36 -> 3/36 (Phase 5)",
                              "cause: assistant-generated Axis amount_figures boxes (regions 1.0.0) spanned the printed frame",
                              "IDRBT split v1 leaked held-out writers 6/7 through their alteration text"]},
}


def main() -> None:
    be = JsonBackend(REPO / "models" / "registry.json")
    doc = be.load()
    changed = 0
    for m in doc.models:
        card = CARDS.get(m.id)
        if not card:
            print("no card for", m.id)
            continue
        for k, v in card.items():
            if not getattr(m, k):
                setattr(m, k, v)
                changed += 1
    doc.schema_version = REGISTRY_SCHEMA_VERSION
    be.save(doc)
    print(f"filled {changed} fields; schema {doc.schema_version}")


if __name__ == "__main__":
    main()
