# ChequeCheck V2 — Phase 2 (field detector) and Phase 3 (field readers)

## Environment

V2 uses its own virtualenv `chequeCheckV2/venv` (Python 3.11, **torch 2.14.0+cu130**,
transformers 4.57.x — still `<5.0`). The V1 venv in `../chequeCheck/venv` has a CPU-only
torch and is left untouched.

```powershell
py -3.11 -m venv venv
.\venv\Scripts\python.exe -m pip install torch==2.14.0 torchvision==0.29.0 --index-url https://download.pytorch.org/whl/cu130
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Phase 2 — field detector

| piece | file |
|---|---|
| training + held-out-font test eval + registration | `train_detector.py`, `config/detector.yaml` |
| model registry (JSON backend, sha256 verified on load/activation) | `cv_core/model_registry.py`, `models/registry.json` |
| same-geometry preprocessing with recorded affine | `cv_core/geometry.py` |
| detector + template fallback | `cv_core/field_detector.py`, `config/profiles/cts2010.yaml` |
| V1-compatible wrapper | `cv_core/roi_extractor.py` |
| visual check sheet for unlabelled sets | `eval/detector_sheet.py` |

```powershell
.\venv\Scripts\python.exe train_detector.py --config config/detector.yaml            # 60 epochs, early stop
.\venv\Scripts\python.exe train_detector.py --time-hours 3.5                          # wall-clock cap
.\venv\Scripts\python.exe train_detector.py --finalize-run models/detector/<run_id>   # eval+register a stopped run
.\venv\Scripts\python.exe -m eval.detector_sheet --images data/printout/photos --out reports/detector/<run_id>/printout_sheet.png
```

Key behaviour:
* **Detection and cropping use the same image.** `prepare_image` deskews the BGR image itself
  (Hough line angle) and records the 2×3 affine original→prepared; every detection carries its box
  in prepared *and* original coordinates.
* **Best box per class** = highest confidence (V1 kept the *last* box above threshold).
* Crops are padded 4–8 px (default 6) and identified by the sha256 of their PNG bytes
  (stored as `data/store/<sha256>.png`).
* **Template fallback** for missing classes: the leaf is located by a scale+offset fit to the detected
  boxes (≥2), else the page contour, else the full image; regions come from `cts2010.yaml`.
  Fallback crops are marked `source="template_fallback"`, have no detector confidence, and the
  readers can never mark them `confident`.
* The registry refuses to activate or load a model whose file sha256 does not match.
* Promotion gate: registered always; `active` only if held-out-font test mAP50 ≥ `activate_min_map50`.

Run used: `det_20261125_145801_yolov8s` (yolov8s, imgsz 1024, AMP, AutoBatch=4 on a 6 GB RTX 4050).
Training was **stopped after 5 epochs**: val mAP50 had plateaued at 0.995 (mAP50-95 0.937), and the
GPU was needed for Phase 3. Test (held-out fonts): **mAP50 0.995, mAP50-95 0.938** — see
`reports/detector/<run_id>/report.md`. These are synthetic numbers. On V1's real sample cheques
(`reports/detector/<run_id>/public_v1_samples_sheet.png`, not committed) date, MICR, bank block, signature
and account number transfer reasonably; payee / amount-words boxes are weaker and there are visible
mistakes. The printout sheet currently uses the *blank* templates because no photos exist yet.

## Phase 3 — field readers

| reader | file | notes |
|---|---|---|
| common interface | `cv_core/readers/base.py` | `ReadResult`, `Candidate`, `Thresholds` |
| TrOCR engine | `cv_core/readers/htr.py` | beam 5 / 5 returns, fp16 on CUDA, configurable model id, line split by projection profile |
| amount in words | `cv_core/readers/amount_words.py` | strict Indian grammar, bounded OSA fuzzy correction (recorded), anchor trimming, re-rank: parse failure disqualifies |
| amount in figures | `cv_core/readers/amount_figures.py` | strip ₹/Rs/terminators, strict grouping regex, recorded look-alike fixes |
| date | `cv_core/readers/date.py` | 8-box detection → per-digit reads + whole-line read on a grid-removed crop; valid calendar dates only |
| payee | `cv_core/readers/payee.py` | `match_against()` returns separate `payee_match` evidence, never overwrites |
| printed (IFSC / account / bank block) | `cv_core/readers/printed.py` | trocr-base-printed; IFSC position-aware fixes; master-CSV lookup → `not_checked` if absent |
| MICR | `cv_core/readers/micr.py` | **optical** E-13B template matching (GnuMICR glyphs, pitch+phase grid search); never claims magnetic verification |
| cascade hook | `cv_core/readers/fallback.py` | disabled; only uncertain critical fields; evidence only |
| extraction stage | `cv_core/extraction.py` | batched GPU calls, provenance, VRAM/latency |
| legacy /scan adapter | `cv_core/pipeline.py` | V1 shape, real scores or `null`, `state`, unrun checks `null` + `not_checked` |

### Confidence

* Score of a recogniser candidate = `exp(length-normalised beam log-prob)` (per-token geometric mean).
  Multi-line words: token-weighted geometric mean over lines. Date per-box: geometric mean of digit
  scores. MICR: weakest character's normalised cross-correlation. These are *model scores*.
* `state = confident` only if `confidence >= threshold[field]`. Thresholds come from
  `calibrate_thresholds.py`: the lowest t with accuracy(conf ≥ t) ≥ 99 % on the synthetic VAL split
  (≥ 30 confident reads), written to `config/thresholds.yaml` with `calibration: synthetic_only`.
  A field with no qualifying threshold is `null` → never confident.
* There are no blend weights: parse/validation failure disqualifies a candidate; otherwise the
  candidate's own model score is used.

```powershell
.\venv\Scripts\python.exe calibrate_thresholds.py --gt data/synth/v1/val/gt.jsonl --work reports/p3/calib_val
.\scripts\run_p3_eval.ps1          # calibrate + synth test (+ printout if data/printout/gt.jsonl) + compare
```

Results: `reports/p3/report.md`, `reports/p3/comparison.md` (vs `reports/v1_baseline/`),
`reports/p3/synth_test/perf.json` (latency, VRAM).

## Not done in Phase 3

* Vision-LLM second recogniser: only the disabled hook (`fallback.enabled: false`). The optional
  Qwen2.5-VL benchmark was not attempted.
* No fine-tuned TrOCR: off-the-shelf `trocr-base-handwritten` is weak on single digits/dates and on
  amount figures; the model id is configurable so a fine-tuned checkpoint can drop in.
