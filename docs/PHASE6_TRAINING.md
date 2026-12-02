# Phase 6 — Dataset management and model training

Date: 2026-12-02. Scope: CTS-2010 (synthetic + photographed printouts) and IDRBT (112 real leaves).
The decision engine and the OCR readers were not changed.

## 1. What was built

| Deliverable | Where |
|---|---|
| Unified dataset loader | `dataio/` — `load(dataset, split)`, `load_all()`, `python -m dataio.loaders` (inventory) |
| Versioned, leakage-controlled splits | `dataio/splits.py`; frozen IDRBT split `datasets/idrbt/splits/idrbt-split-v2.json` |
| Annotation workflow (human labels) | `dataio/annotations.py` (store), `python -m dataio.annotate status / review` |
| Training script | `train_detector_multiformat.py` (`--build-data`, `--train`) |
| Evaluation script | `eval/model_eval.py` (per format + combined; `--compare` applies the activation rule) |
| Model registry update | `cv_core/model_registry.py` (registry-1.1.0 model cards), `scripts/backfill_model_cards.py` |
| Tests | `tests/test_phase6_data.py` |

## 2. Dataset loader

Each dataset keeps its own files and schema. A loader only maps it to a common `Sample`
(`dataio/schema.py`): `sample_id`, `dataset`, `dataset_version`, `split`, `image_path`, `cheque_format`, `layout`,
`groups` (leakage groups: writers, font pool), `annotation_schema`, `fields` (`FieldTruth`) and `boxes` (`BoxLabel`).
**Every label carries a `Provenance`**: `source`, `status`, `annotator`, `created_at`, `detail`.

| source | meaning | used for |
|---|---|---|
| `generator` | synthetic renderer, exact by construction | CTS-2010 synthetic fields + boxes |
| `human` | a named person entered/verified it in the annotation store | overrides everything else |
| `source_metadata` | shipped with the dataset | printout labels.csv; IDRBT per-writer text |
| `derived_rule` | computed from source metadata by a documented rule | IDRBT combined amount (15 leaves `flagged`) |
| `assistant_transcribed` | read off the image by the AI assistant, not human-verified | IDRBT IFSC / account number |
| `assistant_generated` | algorithm written by the assistant | IDRBT semi-automatic boxes |

The schemas really differ, and the loader does not pretend otherwise. Synthetic leaves have exact fields and boxes.
Printouts have transcriptions but no boxes. IDRBT has per-writer metadata, derived amounts, and assistant-made boxes, but
no date or MICR transcription. A field with no label is **absent**, never filled in. `FieldTruth.scoring` tells an evaluator
how a label may be used: `exact`, `tokens` (payee) or `none` (e.g. flagged amounts, impossible dates).

Inventory (`python -m dataio.loaders`):

| dataset | version | samples | splits |
|---|---|---|---|
| cts2010_synthetic | synth-1.0.0/seed20261125 | 5 000 | train 4 000 / val 500 / test 500 (held-out fonts) |
| cts2010_printout | printout/<sha of labels.csv> | 28 photographed | dev 15 (writer 1) / test 13 (writer 2) |
| idrbt | labels-<sha>/boxes-<sha>/human-<sha>/idrbt-split-v2 | 112 | train 62 / test 50 |

**Ground truth never reaches inference.** `api/`, `core/`, `cv_core/` and `validation/` never import `dataio` and never read
`labels.csv` or dataset folders. A test enforces this, so labels.csv cannot become an OCR lookup table.

## 3. Splits and leakage

* **Synthetic**: the generator's own splits. The test split uses a disjoint handwriting-font pool.
* **Printouts**: by writer — writer 1 dev, writer 2 test.
* **IDRBT v2** (new). Each IDRBT cheque carries two writers: the original writer and the alteration writer. **Writers 6
  and 7 are held out in both roles.** Any cheque they wrote on is test, and everything else is train.
  * This fixes a leak in the Phase 5 split (v1). v1 held writers 6/7 out only as the original writer, so their alteration
    handwriting appeared on 7 train cheques.
  * Limitation: Canara, ICICI and Syndicate each have a single original writer for every leaf. A fully writer-disjoint
    split is impossible for those layouts. Their test cheques are the ones with a held-out alteration writer (2 + 2 + 1),
    so per-bank results for those banks are tiny.
  * The split is frozen to a file with a hash. Loading fails if the rule and the file ever disagree, and `--freeze`
    refuses to overwrite a different assignment (bump the version instead).
* The **training data builder refuses any test sample** (hard guard). A test also re-checks the built manifest.
* Format-identifier reference leaves are excluded when format accuracy is measured (1 of the 50 IDRBT test leaves).

## 4. Annotation workflow

IDRBT lacks the following annotations, found by `python -m dataio.annotate status`:

| field | what the sources have | what is missing |
|---|---|---|
| all fields | assistant-generated boxes | **human bounding boxes** (none) |
| date | nothing | **transcription** (dates are handwritten on every leaf) |
| micr_line | nothing | transcription |
| ifsc, account_number | assistant transcription per bank | human verification |
| payee | each writer's own text | the combined text as it appears after alteration |
| amount_words / figures | derived combined value | verification of the 15 flagged leaves; written form of figures |

Workflow (`python -m dataio.annotate review --annotator "<name>" --task box:<field>|text:<field> [--split test]`):
* An OpenCV window shows the leaf. The assistant-generated box is drawn as a **suggestion**, and the annotator accepts it,
  draws a new box, or marks it absent or unreadable. Text tasks show the crop, and the annotator types the value.
* Every decision is **appended** to `datasets/idrbt/annotations/human/annotations.jsonl`: annotator, UTC timestamp,
  status (`accepted` / `corrected` / `absent` / `unreadable`), tool version and the suggestion shown. Source files
  (DATA.xlsx, labels.csv, boxes.json) are never modified. The latest record wins, and history is kept.
* The store **refuses machine identities** (assistant, model, auto, …), so nothing machine-made can become "human" truth.
* Dates are stored exactly as written. An impossible date such as 31/04 is kept and flagged, never "fixed".
* Human labels flow automatically into the loader. Training then prefers human boxes, and `eval/model_eval.py` starts
  reporting IDRBT detection accuracy (`idrbt.detection_human`) as soon as human boxes exist. Until then, **no IDRBT
  detection accuracy is claimed**.

No human annotation was performed in this phase: that requires a person. The workflow is ready, and its logic is tested
with scripted answers.

## 5. Does anything need retraining?

| model | retrain? | reason |
|---|---|---|
| Field detector | **one fine-tune, as a candidate** | Measured defect: Phase 5's shared detector lost 3 IDRBT figures reads. The cause was the label generator (frame-wide Axis figures boxes), now fixed. §6 |
| Handwriting OCR (TrOCR) | **no** | IDRBT has 62 train cheques. A fine-tune would be judged on 45 scored test amounts, where 1–3 cheques is noise, and the amount vocabulary is small enough to memorise. The detector fix comes first, so its effect can be attributed. Not training from scratch, as instructed. |
| Printed OCR | no | Phase 5: TrOCR-printed + IFSC parser fix; PaddleOCR not justified |
| Date digit CNN | no | no real-cheque date transcriptions exist to measure a gain (annotation workflow collects them) |
| Signature verifier | no | IDRBT has no signer-identity labels |
| Format identifier | no | no new failure mode; 45/49 correct, 4 unknown, 0 wrong on IDRBT v2 test |

## 6. Detector: label fix and fine-tune

**Label fix (`config/idrbt_regions.yaml` 1.0.0 → 1.1.0).** I diagnosed this on TRAIN leaves only. The bad Axis figures boxes
came from thin horizontal slivers, 1–4 px tall and 57–537 px long, at the top of the region. These are the printed frame
line left over after translation-only registration. The new filter drops thin, long, **horizontal** components in
handwritten regions. Vertical components are kept because a handwritten "1" can be just as thin. Effect on train leaves:
* Axis figures median box 523×111 → 431×84 px.
* Words boxes no longer include the printed "RUPEES" label.
* Printed classes and signatures unchanged.
* Changed boxes (>2 px): figures 59, words 13, payee 3 of 112. 13 changed train boxes were checked by eye.
* Side effect: a long handwritten "—" after "/" can be trimmed. It carries no value.

Version 1.0.0 is kept as `boxes_idrbt-regions-1.0.0.json`.

**Training** (`train_detector_multiformat.py`): fine-tuned from the active detector with the Phase 5 recipe unchanged:
15 epochs, imgsz 1024, batch 4, lr0 0.002, mosaic 0.3, no flips or rotation, mild scale/translate/HSV. That way any change
is attributable to the labels and the split.
* Train: 1 200 synthetic train leaves + 53 IDRBT v2-train leaves (×6 oversampling).
* Val: 200 synthetic val leaves + 9 IDRBT train-split leaves (checkpoint selection only).
* Dataset version `detmix-51b3e1954824`, recorded in `data/detector_multiformat/manifest.json`. Synthetic labels rebuilt
  through the loader match the generator's own YOLO files (max difference 1e-5).

**Activation rule — written down before any result was seen** (`train_detector_multiformat.py` docstring). The candidate
replaces the active detector only if all of these hold:
1. CTS-2010 synthetic test: per class, recall ≥ active − 0.005 and median IoU ≥ active − 0.01.
2. CTS-2010 printout test: words and figures exact ≥ active, and silent errors not higher.
3. IDRBT v2 test: words and figures exact ≥ active, silent errors not higher, and words or figures **strictly higher**.

## 7. Results — candidate `det_multi_20261202_213952` vs active `det_20261125_145801_yolov8s`

`reports/training/eval_existing.json`, `reports/training/eval_det_multi_20261202_213952.json`.
Test splits only. The candidate's final val mAP50-95 was 0.967, but that is a checkpoint-selection number, not a generalisation claim.

**CTS-2010, synthetic test (200 leaves, generator boxes): recall@0.5 / median IoU**

| class | active | candidate |
|---|---|---|
| bank_block | 1.000 / 0.965 | 1.000 / 0.970 |
| ifsc | 1.000 / 0.944 | 1.000 / 0.956 |
| account_number | 1.000 / 0.957 | 1.000 / 0.964 |
| payee | 1.000 / 0.956 | 1.000 / 0.962 |
| amount_words | 1.000 / 0.956 | 1.000 / 0.964 |
| amount_figures | 1.000 / 0.951 | 1.000 / 0.959 |
| date | 1.000 / 0.978 | 1.000 / 0.981 |
| signature | 1.000 / 0.958 | 1.000 / 0.963 |
| micr_line | 0.970 / 0.887 | 0.970 / 0.941 |

**End-to-end, exact (confident / silent errors)**

| | CTS-2010 printouts (13) active | candidate | IDRBT v2 test active | candidate | combined active | candidate |
|---|---|---|---|---|---|---|
| amount_words | 5 (3/0) | 6 (5/0) | 4/45 (4/0) | **16/45** (7/**1**) | 9/58 | 22/58 |
| amount_figures | 2 (0/0) | 3 (1/0) | 9/45 (3/0) | **13/45** (5/**1**) | 11/58 | 16/58 |
| both amounts correct | 0/13 | 0/13 | 3/45 | 7/45 | 3/58 | 8/58 |
| ifsc | 9/13 | 8/13 | 46/50 | 47/50 | 55/63 | 55/63 |
| account_number | 13/13 | 13/13 | 44/50 | 49/50 (49/**1**) | 57/63 | 62/63 |
| date | 5/12 | 5/12 | not labelled | not labelled | 5/12 | 5/12 |
| payee token recall | 0.154 | 0.308 | 0.178 | 0.268 | 0.173 | 0.276 |
| template fallbacks | 0 | 0 | 37 | **0** | 37 | 1 |

IDRBT by layout, words / figures exact (active → candidate): Axis 4→13 / 9→13 of 40, Canara 0→2 / 0→0 of 2,
ICICI 0→0 / 0→0 of 2, Syndicate 0→1 / 0→0 of 1. Format identification is unchanged: 45/49 correct, 4 unknown, 0 wrong.
Time is 8.8 s per cheque for the active model and 9.2 s for the candidate.

**Activation rule outcome (`python -m eval.model_eval --compare existing det_multi_20261202_213952`): KEEP ACTIVE MODEL.**
All 18 CTS-2010 synthetic checks pass, the printout checks pass, and the IDRBT gains are large. But the rule requires that
silent errors do not rise, and on IDRBT they went from **0 to 3**:

1. **Axis amount (counted twice, words + figures).** The leaf reads 5,75,010 in figures and "five lack seventy five thousand
   and ten" in words. I checked the crop: the derived label is correct. The candidate's words box missed the trailing
   "and ten", and the figures reader read "010" as "000". Both wrong reads said 5,75,000, **and their agreement made the
   result confident.** This is exactly the failure that cross-field agreement cannot catch.
2. **Syndicate account number.** It was read as `300020101`, a 9-digit prefix of the 15-digit number, yet marked confident.
   This is a reader-side weakness: a truncated account number should not be confident. A tighter crop exposed it.

The rule was fixed before the results were seen, so it was not relaxed afterwards. The candidate stays registered as a
**candidate**, with these findings in its `known_limitations`.

**What would make it activatable** (next phase, each change measured on dev/train data first):
* Words box extent: trailing words that run past the box edge.
* Account-number confidence: refuse a confident result when the digit count is not plausible for the bank, or is shorter
  than the printed field. That is a reader change, outside this phase.
* Human-verified IDRBT boxes and amounts through the annotation workflow, so that both training and evaluation stop
  depending on assistant-made labels.
* A new IDRBT test set, or human-annotated additional leaves: this test split has now been used for two comparisons.

## 8. Model registry (registry-1.1.0)

Each entry now records:
* name, version and architecture
* training datasets and the dataset version
* training configuration
* evaluation metrics (`model_eval --register-metrics`)
* sha256 of the model file, verified on every load
* hardware (captured in the training process by `hardware_info()`)
* known limitations

The fields are optional, so older registry files still load. Older entries were backfilled only with documented facts.
Hardware for the 2026-11-25 models is marked **not recorded** rather than guessed.

## 9. Privacy fixes made in this phase
* Real IDRBT IFSC/account values moved out of `eval/printed_benchmark.py` (committed source) into git-ignored
  `datasets/idrbt/annotations/assistant/printed_fields.json`.
* Per-cheque IDRBT evaluation items (raw payee reads = real names) moved out of `reports/` into git-ignored
  `datasets/_eval/`. Reports keep counts only.

## 10. Reproducing
```
venv\Scripts\python -m dataio.loaders                       # inventory
venv\Scripts\python -m dataio.splits --check                # split v2 matches its frozen file
venv\Scripts\python -m dataio.annotate status               # what is (not) annotated
venv\Scripts\python -m eval.idrbt_boxes --build             # assistant-generated IDRBT boxes (regions 1.1.0)
venv\Scripts\python train_detector_multiformat.py --build-data --train
venv\Scripts\python -m eval.model_eval --tag existing
venv\Scripts\python -m eval.model_eval --weights models\detector\<run>\weights\best.pt --tag <run> --register-metrics field_detector:<run>
venv\Scripts\python -m eval.model_eval --compare existing <run>
venv\Scripts\python -m pytest tests\test_phase6_data.py
```
Hardware used: NVIDIA RTX 4050 Laptop GPU (6 GB), 15.7 GB RAM, Windows 11, torch 2.14 + CUDA 13.0, ultralytics 8.4.218.
Only one large model is in GPU memory at a time: evaluation and training are never run together.
