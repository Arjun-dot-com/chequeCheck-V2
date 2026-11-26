# ChequeCheck V2 — Phase 1: synthetic data, evaluation harness, V1 baseline

Phase 1 adds three things to the V1 code base without changing V1 behaviour:

| package | purpose |
|---|---|
| `synth/` | Synthetic CTS-2010-*style* cheque generator (fictional banks only), blank printable templates, printout loader |
| `eval/` | Pipeline-agnostic evaluation: `preds.jsonl` vs `gt.jsonl` → `report.md` / `report.json` |
| `eval/v1_adapter.py` | Runs the unmodified V1 detector + recogniser and writes V2-format predictions |

Configs: `config/synth.yaml` (`version: synth-1.0.0`), `config/eval.yaml` (`version: eval-1.0.0`).

## What the synthetic data is — and is not

* Layout follows the CTS-2010 *zones* approximately (202 × 92 mm leaf, date boxes,
  amount box, MICR clear band). It is **not** a certified CTS-2010 layout.
* Every bank is fictional; IFSC prefixes start with `X` so they cannot match a real
  bank code. Images carry a small "SYNTHETIC SPECIMEN" print.
* The MICR line is drawn with the GnuMICR E-13B *font*. That is the look of a MICR
  line only — nothing in this project reads or verifies magnetic ink.
* No paper, UV, watermark or other security-feature simulation is attempted, and no
  check in this system claims to verify them.
* Handwriting comes from fonts. A model that does well here may still fail on real
  handwriting ("handwriting-font illusion"). The test split therefore uses
  **held-out fonts** (La Belle Aurore, Cedarville Cursive, Reenie Beanie) that never
  appear in train/val, and the printout set gives a real-handwriting check.

## Commands (PowerShell, from `chequeCheckV2/`)

```powershell
# 0. one-off: fonts (10 handwriting fonts + GnuMICR) -> data/fonts/
python -m synth.download_fonts

# 1. smoke test (200 train; val/test scaled to the configured ratio)
python -m synth.generate --config config/synth.yaml --n-train 200
# full dataset 4000 / 500 / 500
python -m synth.generate --config config/synth.yaml

# 2. contact sheet of samples with label boxes
python -m synth.contact_sheet --split-dir data/synth/v1/test --split-dir data/synth/v1/train --n 6 --out reports/synth_samples.png

# 3. printout set
python -m synth.blank_templates --n 30            # data/printout/blank_cheques.pdf + labels.csv
#   print at 100% (Actual size), have people fill them in, scan them into data/printout/filled_cheques.pdf, then:
python -m eval.printout_prep all   # pages -> photos/page_XX.jpg (bytes untouched); page -> template by SIFT+RANSAC on
                                   # the PRINTED zones + MICR-band glyph comparison between sibling leaves (no OCR);
                                   # MATCHES.md / matches.json; photo_file in labels.csv; review/page_XX_tpl_YY.png sheets
#   fill the handwritten columns in labels.csv (use the review sheets), then:
python -m synth.printout_loader --csv data/printout/labels.csv --photos data/printout/photos --out data/printout/gt.jsonl
#   The printout group is read with the date plausibility window OFF (config/eval.yaml group_settings: writers used
#   arbitrary dates); its capture conditions are recorded there and copied into every evaluation report.

# 4. V1 baseline (+ eval)
python -m eval.v1_adapter --gt data/synth/v1/test/gt.jsonl --out reports/v1_baseline/preds.jsonl --report-dir reports/v1_baseline
#   diagnostic: V1 TrOCR on ground-truth boxes (NOT an achievable pipeline result)
python -m eval.v1_adapter --oracle-boxes --gt data/synth/v1/test/gt.jsonl --out reports/v1_trocr_oracle_boxes/preds.jsonl --report-dir reports/v1_trocr_oracle_boxes

# 5. evaluate any pipeline (repeat --gt for more groups; groups are never averaged)
python -m eval.run_eval --pred preds.jsonl --gt data/synth/v1/test/gt.jsonl --gt data/printout/gt.jsonl --out reports/<name>/

# tests
python -m pytest -q
```

## Output layout

```
data/synth/v1/
  dataset.yaml                     # YOLO: 0 bank_block 1 ifsc 2 account_number 3 payee 4 amount_words
                                   #       5 amount_figures 6 date 7 signature 8 micr_line
  manifest.json                    # config version, seed, counts, font pools, MICR mode
  {train,val,test}/images/*.jpg
  {train,val,test}/labels/*.txt    # YOLO txt
  {train,val,test}/gt.jsonl        # synth.schema.ChequeGT, one per image
  bank_seed.json                   # accounts, signatories, cheque books, balances, Positive Pay, issued cheques
  ref_signatures/<signatory>_<k>.png
```

Ground truth per image (`ChequeGT`): text and normalised values for every field
(`amount_paise` int, `date_iso`, `ifsc`, MICR parts), boxes per class in image pixels,
the cheque quad, fonts per role, flags (strike-out, crossing, `micr_font`,
`rupee_symbol`), every augmentation parameter (including the homography) and the
config version + seed.

Determinism: image *i* of split *s* is generated from `SeedSequence([seed, s, i])`.
The same config + seed gives byte-identical output whatever the worker count (tested).

## Prediction format (`eval.schema.ChequePrediction`)

Each field carries `state` (`confident | uncertain | not_detected | unsupported`),
`value`, `normalised` (money in int paise), `confidence` (a model score in [0, 1] or
`null`), `calibrated` (`false | "synthetic_only" | true`), and `provenance` (input image
sha256, preprocessing steps, crop box + crop sha256, detector / recogniser id + version
+ sha256, raw output, top-k candidates, normalisation steps).

## Metrics

Per field and per evaluation group (synthetic / public / printout — never averaged):
exact match (on NFKC, upper-cased, whitespace-collapsed text; date = digits only),
CER, detected rate, **coverage** (share marked confident), **accuracy when confident**,
**silent-error rate** (critical field marked confident but wrong, over all GT items),
ECE (only over predictions that carry a model confidence), state counts, and exact match
per handwriting font. Normalised values (`amount_paise`, `date_iso`, `cheque_number`)
are exact-match only. Cheque level: share of cheques with ≥ 1 silent critical error.
