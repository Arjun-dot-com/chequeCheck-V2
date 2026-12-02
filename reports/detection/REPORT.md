# Phase 5 — Multi-format field detection and OCR

Date: 2026-12-02. Formats: **CTS-2010** (synthetic leaves + printouts) and **IDRBT** (112 scanned leaves from four banks).
The decision engine was not changed in this phase.

## 1. Summary of decisions

| Question | Decision | Evidence |
|---|---|---|
| Which detector is active? | **Existing detector stays active** (`field_detector:det_20261125_145801_yolov8s`). Shared detector `det_shared_20261202_195734` is registered as a **candidate** only. | §3: no CTS-2010 regression, but the IDRBT result is mixed (words +4, figures −3), and the cause of the figures loss is known (§3.3). |
| Separate detector per format? | **Not justified.** | The existing detector is not tied to CTS-2010 positions (stress test, §2.1). The shared model kept CTS-2010 performance while learning IDRBT, so one model can carry both formats. |
| PaddleOCR for printed fields? | **No. TrOCR-printed is kept.** | §4: small, mixed differences (IFSC +6/112 for Paddle, account −3/112). They don't justify a second OCR framework in the 6 GB GPU budget. |
| IFSC parser | **Fixed.** | IDRBT IFSC parsed-exact 17 → 101/112; synthetic unchanged (147/150). |
| Preprocessing variants | **Original crop stays primary.** | §5: differences of 0–4 samples on dev data. |
| MICR | New layout `india_cts_no_account` (real leaves without the short-account group). | Unit-tested; incomplete lines are still rejected, never completed by guessing. Only optical E-13B reading — **no magnetic verification is claimed.** |

## 2. Existing detector — where it works and where it fails

### 2.1 CTS-2010 (synthetic test split, 200 leaves, ground-truth boxes)
`python -m eval.detector_benchmark --n 200 --stress` → `benchmark_existing.json`

| class | recall@0.5 | median IoU | stress recall | stress IoU |
|---|---|---|---|---|
| bank_block | 1.000 | 0.965 | 1.000 | 0.957 |
| ifsc | 1.000 | 0.944 | 1.000 | 0.918 |
| account_number | 1.000 | 0.957 | 1.000 | 0.923 |
| payee | 1.000 | 0.956 | 1.000 | 0.942 |
| amount_words | 1.000 | 0.956 | 1.000 | 0.948 |
| amount_figures | 1.000 | 0.951 | 1.000 | 0.927 |
| date | 1.000 | 0.978 | 1.000 | 0.968 |
| signature | 1.000 | 0.958 | 0.995 | 0.949 |
| micr_line | 0.970 | 0.887 | 0.970 | 0.895 |

*Stress* = leaf shrunk to 70 % and moved to a random offset (GT boxes transformed the same way). Performance barely changes,
so **the detector does not depend on fixed CTS-2010 positions**. IoU is computed in **original image coordinates**
(`box_in_original`), so the resize/deskew → original mapping is checked too; no coordinate errors were found.

### 2.2 IDRBT
IDRBT has **no human-drawn ground-truth boxes**, so no detection accuracy is claimed for it. What is reported:
- *Detection presence* (did the detector return a box, or fall back to the template?), and
- *End-to-end* field correctness against the dataset's labels (amount derived from the label sheet; payee tokens).

With the existing detector on the IDRBT test split (40 leaves, 36 with a consistent amount label), 28 detections fell back to
the template: amount_figures 10, payee 10, amount_words 8. Account number was missing on 10 leaves and signature on 4. Failures depend on
appearance (bank layouts, printed frames, ink colour), not on position.

## 3. Shared detector (CTS-2010 + IDRBT) vs existing

Training: `train_detector_shared.py --build-data --train` — fine-tuned from the active detector, 15 epochs at imgsz 1024.
Data: 1 200 synthetic train leaves + 62 IDRBT train-split leaves (×6 oversampled). Validation: 200 synthetic val leaves + 10 held-out
IDRBT train-split leaves. **No test image of either format was used for training.** Final val mAP50 0.995 / mAP50-95 0.964.

### 3.1 CTS-2010 regression (synthetic test, GT boxes) — `benchmark_shared.json`
| class | recall existing → shared | median IoU existing → shared |
|---|---|---|
| bank_block | 1.000 → 1.000 | 0.965 → 0.978 |
| ifsc | 1.000 → 1.000 | 0.944 → 0.956 |
| account_number | 1.000 → 1.000 | 0.957 → 0.966 |
| payee | 1.000 → 1.000 | 0.956 → 0.966 |
| amount_words | 1.000 → 1.000 | 0.956 → 0.969 |
| amount_figures | 1.000 → 1.000 | 0.951 → 0.959 |
| date | 1.000 → 1.000 | 0.978 → 0.986 |
| signature | 1.000 → 1.000 | 0.958 → 0.966 |
| micr_line | 0.970 → 0.970 | 0.887 → 0.943 |

Stress: same picture. amount_words 199/200 (one template fallback) vs 200/200; signature 200/200 vs 199/200. **No regression.**

### 3.2 IDRBT test split, end-to-end — `idrbt_test_existing.json` vs `idrbt_test_shared.json`
| metric | existing | shared |
|---|---|---|
| amount_words exact | 7/36 | **11/36** |
| amount_figures exact | **6/36** | 3/36 |
| both correct | 2/36 | 2/36 |
| silent errors (confident and wrong), words/figures | 0 / 0 | 0 / 0 |
| payee mean token recall | 0.185 | **0.267** |
| template fallbacks (all classes) | 28 | **1** |
| fields not detected | 18 | 3 |
| s / cheque | 7.84 | 6.77 |
| words exact per bank (Axis/Canara/ICICI/Syndicate) | 2/24, 2/5, 2/4, 1/3 | 2/24, 5/5, 2/4, 2/3 |
| figures exact per bank | 6/24, 0/5, 0/4, 0/3 | 3/24, 0/5, 0/4, 0/3 |

### 3.3 Why the shared detector loses Axis figures
I compared crops from the two detectors on the 5 Axis leaves where the figures result got worse. The shared detector boxes the
**whole printed amount frame** (frame lines, empty space, and the "₹" cut at the edge). The existing detector boxes only the
handwriting. The cause is in the training labels: the semi-automatic Axis `amount_figures` boxes are frame-wide (median
538 px wide), so the model learned the frame. **The labels are at fault, not the shared approach.**

I did **not** fix the labels and retrain in this phase. The failure was found on the test split, so tuning against it would
turn the test set into a development set. Recommended next step: tighten the Axis figures labels (handwriting-only box),
re-check them on the **train** split only, retrain, and evaluate once more on test.

## 4. Printed fields: TrOCR-printed vs PaddleOCR
`eval/printed_benchmark.py` (+ `eval/paddle_runner.py`, run in an **isolated** venv — PaddleOCR was never installed in the project venv).
Both readers get the same crops (known boxes) and their output goes through the same parsers. Numbers are after the IFSC parser fix:

| set:field | TrOCR exact | Paddle exact | TrOCR CER | Paddle CER |
|---|---|---|---|---|
| CTS-2010 synthetic : IFSC | 147/150 | 150/150 | 0.002 | 0.001 |
| CTS-2010 synthetic : account | 150/150 | 150/150 | 0.000 | 0.000 |
| IDRBT : IFSC | 101/112 | 107/112 | 0.653* | 0.660* |
| IDRBT : account | 100/112 | 97/112 | 0.040 | 0.052 |
| s / crop | 0.225 (GPU) | 0.174 (CPU) | | |

\*IDRBT IFSC CER is high for both because the crop also contains the printed label ("IFSC Code") and the CER metric includes the label text.
Neither reader is better across the board. Adding PaddleOCR would add a second deep-learning framework and memory pressure for a few
crops, so it is not adopted. Failures stay visible: a parse failure is reported as such, never filled in.

**IFSC parser fix** (`cv_core/readers/printed.py`): real leaves print a label before the code. The parser now (1) strips an
`IFS…` prefix, (2) reads the 11 characters after the last `IFSC`/`CODE` label, or (3) accepts a *unique* valid 11-character
window. Two different valid codes → failure ("ambiguous"), never a guess. Tested in `tests/test_phase5_detection.py`.

## 5. Preprocessing variants (dev data only)
`python -m eval.preprocess_variants` → `preprocess_variants.json`. Data: printout writer 1 (detector crops) and the IDRBT **train** split
(semi-automatic crops). IDRBT test and printout writer 2 were never used. Original crops are always kept.
Reader = TrOCR-handwritten primary path only, so absolute numbers are lower than the full pipeline's (the printout figures 0/15 reflects this reduced setup).

| set:field | original | grey | CLAHE | contrast | Otsu |
|---|---|---|---|---|---|
| printout dev : words | 4/15 | 5/15 | 5/15 | 5/15 | 4/15 |
| printout dev : figures | 0/15 | 0/15 | 0/15 | 0/15 | 0/15 |
| IDRBT train : words | 12/61 | 13/61 | 13/61 | 16/61 | 15/61 |
| IDRBT train : figures | 5/61 | 6/61 | 5/61 | 5/61 | 7/61 |

The largest gain is 4/61, and different variants win on different fields. That is not enough to change the pipeline, so the
original crop stays the primary input. Contrast stretch on IDRBT words is worth re-testing on a larger dev set.

## 6. OCR behaviour (unchanged principles, verified)
- **Payee**: raw text preserved; no forced name matching (canonical schema keeps candidates only).
- **Amount words**: Indian-grammar parser (lakh/crore); unparseable text → not a value.
- **Amount figures**: digit-focused; Indian comma grouping understood; non-digits are not blindly stripped.
- **Date**: DD/MM/YYYY validated; an invalid date is reported, and digits are never changed to make it valid.
- **Confidence**: reader-derived; two readers agreeing does not give 100 %. The figures read in the visualisation example below
  ("30/-" misread) stays *uncertain*. Fallback readers are recorded in provenance.
- **Resources**: one detector and one TrOCR model in memory at a time; benchmarks run models one after another.

## 7. Visualisations (local only)
`python -m eval.visualise_fields --n 3` → `reports/detection/vis_cts2010_*.jpg`, `vis_idrbt_*.jpg` (green = detector box,
orange = template fallback; label = field, state, value). Also `idrbt_boxes_sheet_0*.jpg` (semi-automatic boxes) and
`idrbt_median_<bank>.jpg`. **All jpgs are git-ignored**: the IDRBT images show real account numbers and names.

## 8. IDRBT semi-automatic boxes (method disclosure)
`eval/idrbt_boxes.py` + `config/idrbt_regions.yaml`: register every leaf of a bank to that bank's first leaf (phase correlation)
→ per-pixel median = printed form → (scan − median) = handwriting. Inside per-bank coarse regions, printed classes take the
ink of the median and written classes take the ink of the difference. Boxes are labelled `assistant-generated` in
`datasets/idrbt/annotations/boxes.json`. 4 of 7 contact sheets were checked by eye. 2 leaves are unsigned. They are **not** human
ground truth, which is why no IDRBT detection accuracy is claimed. Known defect: Axis `amount_figures` boxes include the frame (§3.3).

## 9. Known limitations (IDRBT)
- No human box annotations → detection is judged only through end-to-end reading.
- Handwriting reading is the bottleneck: best words exact is 11/36 and figures 6/36. Axis (24 of 36 test leaves, writers 6 and 7 unseen)
  is hardest.
- 3/40 test leaves are identified as format `unknown` and handled by the generic path.
- Test set is small (36 scored), so differences of 1–3 cheques are within noise.
- MICR lines on IDRBT scans are often faint; reading is optical only.

## 10. Commands
```
venv\Scripts\python -m eval.detector_benchmark --n 200 --stress [--weights W --tag T]
venv\Scripts\python -m eval.idrbt_fields --split test [--weights W --tag T]
venv\Scripts\python -m eval.idrbt_boxes --medians --build
venv\Scripts\python train_detector_shared.py --build-data --train
venv\Scripts\python -m eval.printed_benchmark --dump D --trocr D --compare D
venv\Scripts\python -m eval.preprocess_variants
venv\Scripts\python -m eval.visualise_fields --n 3
venv\Scripts\python -m pytest tests/test_phase5_detection.py
```
To activate a candidate: `ModelRegistry("models/registry.json").set_status("<id>", "active")` — only after it passes both benchmarks.
