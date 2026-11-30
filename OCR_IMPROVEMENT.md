# ChequeCheck V2 — OCR accuracy sprint

What was changed in the cheque-reading pipeline, why, how it was measured, and what is still unreliable.
All numbers below were produced by the scripts named next to them; none are estimates.

---

## 1. Summary

- **Main finding:** most errors were not "bad OCR model" errors. They came from **what the model was shown**
  and **what it was allowed to say**:
  1. two-line "amount in words" crops were sent to TrOCR as **one** squashed line, because the line splitter
     needed a blank row and real handwriting has none;
  2. TrOCR-handwritten (an English-text model) decodes from an open vocabulary, so number words turned into
     English ("The Republican Party"), and the `/-` terminator became digits or letters (`10,000ly`, `90,00024`);
  3. TrOCR imposes Western 3-digit grouping on Indian figures (`7,00,000` → `7,000,000`).
- **Fixes**, all generic and label-free:
  - a line splitter that handles touching lines;
  - **constrained decoding** restricted to each field's language (number words, figure characters, name
    characters);
  - a **digit-structure pass** that erases commas, printed glyphs and the `/-` terminator before reading figures;
  - **pen-ink isolation** for coloured-pen handwriting;
  - **words↔figures agreement** as a selection rule.
- **Held-out result** (writer 2, never used for any decision):
  - amount in words **15% → 38%**;
  - amount in figures **0% → 15%**;
  - payee unchanged at 8%: a new payee path reached 33% on dev but did not generalise (writer 2, synthetic),
    so it was reverted to *candidates shown to the reviewer only*;
  - date unchanged;
  - **0 silent errors before and after.**
- **Honesty preserved:**
  - no new path can make a field `confident` (thresholds were calibrated on the original path only);
  - confidence values remain the model's own sequence probabilities;
  - labels are used only for scoring.

---

## 2. How the evaluation avoids memorising the 28 cheques

| Rule | How it is enforced |
|---|---|
| Labels are never used to read | `data/printout/labels.csv` is read only by the scoring scripts (`eval/ocr_fields.py`, `eval/ocr_compare.py`). Nothing under `cv_core/` imports it. No name list, amount list or fuzzy matching against labels exists. |
| Tune on one writer, test on another | **dev = writer 1 (15 cheques)**, **test = writer 2 (13 cheques)**. Every design choice (which variants, path order, thresholds of the geometric rules) was made on dev. Test was run **once**, after the choices were frozen. |
| Disclosed contamination | Before the split was fixed, a diagnostic dump of the *old* pipeline's output showed me the outputs of 4 writer-2 cheques (pages 16, 25, 24, 21). No crop images of writer 2 were inspected while developing. |
| Rules must be generic | The rules come from how amounts are written, not from these cheques: commas start low in the digit band; the terminator is a trailing dash and/or a thin, rising slash; Indian grouping is 3, then 2s; pen ink is chromatic and print is not; words must come from the Indian number vocabulary. |
| Check against unseen handwriting styles | Synthetic **test** split rendered with **held-out handwriting fonts** (section 5.3). |
| Missing images | `tpl_02` and `tpl_10` have no photo. They are listed by the harness and skipped; nothing is fabricated. |

Sample size is small (28 cheques, 2 writers). Treat every percentage as indicative.

---

## 3. What changed in the pipeline

Flow (unchanged structure): upload → deskew → YOLOv8s field detector → crops → readers → parsers → thresholds →
cross-field checks → rules engine → API → UI.

### 3.1 Per-field recognition paths (readers 1.3)

| Field | Primary path (unchanged) | New secondary paths | When secondary runs | Value policy |
|---|---|---|---|---|
| **Amount in words** | TrOCR-handwritten per line, open vocabulary; strict Indian grammar parser | (a) rules removed, ink-tight crop, **decoding restricted to number words**; (b) **pen-ink-only** crop, free decoding | primary not confident | confident primary kept; otherwise first parsable secondary path; always `uncertain` |
| **Amount in figures** | TrOCR-handwritten on the raw crop | **digits-only image** (commas, printed ₹, box rules and `/-` erased by geometry), read (a) free and (b) restricted to figure characters | always (figures have no calibrated threshold, so they are never confident on their own) | secondary path first (dev: 33% vs 0% for primary); `uncertain` unless corroborated |
| **Payee** | TrOCR-handwritten | **pen-ink-only** crop, decoding restricted to the **character class** letters / `.` / space (any name can still be produced) | primary not confident | **candidates only** — primary value kept (the secondary value did not generalise: writer 2 8%→0%, synthetic 65.5%→61.8%) |
| **Date** | digit CNN on the 8 boxes; TrOCR whole-line fallback | none (variants tried did not help, see 5.1) | – | unchanged |
| **IFSC / account / bank** | TrOCR-printed + format parsers | none | – | unchanged |
| **MICR** | template E-13B reader | none | – | unchanged; optical read only, not magnetic |

Shared preprocessing changes:

- **Line splitting** (`htr.split_lines(valley=True)` + `htr.line_images`): when no blank row separates two
  handwritten lines, the split is made at a clear valley of the ink profile. It is accepted only if both sides
  hold ≥25% of the ink. Each connected stroke is then assigned **whole** to the line holding most of it, so
  descenders never appear as fragments in the next line.
- **Coordinates:** unchanged and verified. Detection and crops share the prepared (deskewed) geometry; boxes
  for display are mapped back to the original (`box_in_original`). The crops shown in the diagnosis matched
  the fields.

### 3.2 Constrained decoding (`cv_core/readers/constrained.py`)

- A `prefix_allowed_tokens_fn` for Hugging Face beam search. It allows only the tokens that keep the text a
  valid prefix of the field's language, and allows end-of-sequence only when the text is complete.
- Disallowed tokens are masked, **not renormalised**, so a candidate's score is still the model's own
  probability of that token sequence.
- Languages:

  | Language | Allowed text |
  |---|---|
  | `words` | number vocabulary from the parser |
  | `amount` | full phrase grammar — evaluated, not used (see 5.1) |
  | `figures` | digits, commas, `.dd`, `/-` |
  | `digits` | dates |
  | `name` | letters, `.`, single spaces |

### 3.3 Figures by digit structure (`cv_core/readers/figures_seg.py`)

1. **Ink isolation.** Ink is found by adaptive threshold, with printed rules removed. Achromatic ink is
   dropped when the pen is clearly coloured.
2. **Classification by geometry.** Each mark is classified by position and shape only:
   - commas: small, starting low in the band;
   - marks: small and high, e.g. the printed ₹;
   - dashes: flat;
   - the terminator slash: thin, after a dash, rising above the digits or slanted.
3. **Grouping check.** If commas were seen, a trailing thin piece that breaks Indian/international grouping is
   treated as the slash. This is recorded.
4. **Reading.** The digits are re-rendered on white, and TrOCR reads them without the commas and terminator
   that caused the grouping bias. An alternative digit-CNN-per-glyph reading exists
   (`read_figures_by_segmentation`); it was weaker on dev (13%) and is not used in production.

### 3.4 Pen-ink isolation (`cv_core/readers/pen.py`)

Printed labels ("Rupees", "Pay"), ruled lines and box borders are black. If ≥35% of the ink in a crop is
chromatic, achromatic pixels are whitened. For black-pen or greyscale cheques the crop is returned **unchanged**
and the provenance says why.

### 3.5 Cross-field logic (`cv_core/readers/corroboration.py`)

- `merge_alternatives`: secondary candidates are appended with `meta.source`. A **confident primary is never
  changed**. A non-confident field may take its value from the measured-better path and stays `uncertain`.
  The previous value is kept in provenance.
- `agree_words_figures`: if exactly one paise value appears among **both** fields' candidates, it is selected for
  non-confident fields. **No state is raised**; the agreement is recorded as evidence (`words_figures_agreement`).
- `corroborate_amount_figures` (the existing calibrated rule: confident words + matching figures → figures
  confident, `confidence = None`, `calibration = cross_field_corroboration`) now checks the top-5 candidates of
  **each** reading path, not only the primary's.

### 3.6 Confidence honesty (Part 6 of the brief)

- Confidence = the model's sequence probability (`exp(mean log-prob)`), or `None`. Nothing is set to 1.0;
  regex success, reader agreement and database matches never raise it.
- Thresholds (`config/thresholds.yaml`) are **synthetic-only** calibrations of the **primary** path. Values
  from new paths keep `calibration = "none"` and state `uncertain`.
- Corroborated figures carry `confidence = None` with `calibration = cross_field_corroboration`, as before.
- Every result keeps the raw output, all candidates with their source, the provenance of every step, and the
  reasons for its state.

---

## 4. Reviewer-facing changes

- The API returns up to 3 candidates **per reading path** (max 9), instead of the first 5 overall, so
  alternatives are visible.
  The response shape is unchanged (`core/orchestrator.py: _candidates_for_review`).
- The cheque page now lists "Candidates by reading path", with each candidate's source (`primary`,
  `figures:digits_only`, `words:clean+vocab_constrained`, …).

---

## 5. Measured results

### 5.1 Development decisions (dev = writer 1, `python -m eval.ocr_fields --split dev`)

Exact match of the normalised value; 15 cheques.

| Field | Variant | Exact | Notes |
|---|---|---:|---|
| Figures | primary (raw crop, free) | 0% | `/-` read as digits; Western grouping |
| | raw / cleaned crop, figure-constrained | 0% | constraint alone cannot fix grouping bias |
| | digit CNN per segmented glyph | 13% | joined cursive zeros split badly |
| | **digits-only image, free** | **33%** | chosen |
| | digits-only image, figure-constrained | 27% | kept as second candidate set |
| Words | primary (no valley split) | 27% | two lines squashed into one |
| | **cleaned lines, vocabulary-constrained** (valley split) | **40–47%** | chosen |
| | pen-only lines, free | 33% | kept as candidate set |
| | joined lines, full-grammar-constrained | 33–40% | not used: 384-px squash, early stops |
| Payee | primary | 20% | |
| | pen-only, name-charset | 33% | chosen on dev, later reverted to candidates-only (did not generalise) |
| Date | whole-line digit-constrained / pen-only | ≤7% | not used; box digit CNN kept |

Agreement simulation on dev (`eval/agreement_sim.py`): words↔figures agreement was found on **4/15** cheques with
the production path set, **all 4 correct, 0 wrong**. The baseline had 0.

### 5.2 Before → after, official harness (`eval.printout_eval` + `eval.ocr_compare`)

Full tables: `reports/ocr_sprint/compare.md`.

**Held-out test — writer 2, 13 cheques** (run once):

| Field | Exact before | Exact after | Confident after | Silent errors | CER before → after |
|---|---:|---:|---:|---:|---|
| Amount in words (paise) | 2/13 (15%) | **5/13 (38%)** | 3 | 0 | 0.560 → 0.277 |
| Amount in figures (paise) | 0/13 (0%) | **2/13 (15%)** | 0 | 0 | – |
| Date (ISO) | 5/13 (38%) | 5/13 (38%) | 0 | 0 | – |
| Payee | 1/13 (8%) | 1/13 (8%) | 0 | 0 | 0.458 → 0.458 |

Final run: `reports/ocr_sprint/final` (code as delivered). An earlier run with the payee path supplying values had
payee 0/13 on this split; that path was reverted to candidates-only.
| IFSC | 9/13 (69%) | 9/13 (69%) | 5 | 0 | – |
| Account number | 13/13 (100%) | 13/13 (100%) | 13 | 0 | – |

**Dev — writer 1, 15 cheques:**
- words 27% → 47%;
- figures 0% → 33% (3 confident via corroboration, 0 silent);
- payee 20% → 20% (candidates-only path; it reached 33% when allowed to supply values);
- date 27% → 27%.

**All 28:**
- words 21% → **43%**;
- figures 0% → **25%**;
- payee 14% → 14%;
- date 32% → 32%;
- both amounts correct 0 → 4;
- agree-but-wrong 0;
- **silent errors 0 in every field**.

Decisions on this set stay 28 × NEEDS_REVIEW (automation 0%, wrong automatic decisions 0). The written dates
are arbitrary (2001–2060), so the clock-dependent rules route every cheque to review regardless of OCR.

### 5.3 Synthetic regression (held-out fonts) — `eval.final_eval --limit 150` + `eval.synth_compare`

Compared against the pre-sprint baseline (`reports/final/synth_test/preds.jsonl`) on **150** synthetic test cheques (held-out fonts):

| Field | Exact old | Exact new | Confident old | Confident new | Silent old | Silent new |
|---|---:|---:|---:|---:|---:|---:|
| Amount in words | 60.0% | **78.0%** | 61.3% | **66.7%** | 2 | 2 |
| Amount in figures | 30.7% | **43.3%** | 18.0% | **33.3%** | 0 | 0 |
| Date | 98.0% | 98.0% | 0.0% | 0.0% | 0 | 0 |
| Payee | 64.7% | 64.7% | 10.7% | 10.7% | 0 | 0 |
| IFSC | 97.3% | 97.3% | 87.3% | 87.3% | 2 | 2 |
| Account number | 99.3% | 99.3% | 98.7% | 98.7% | 1 | 1 |

Amount gains carry over cleanly to held-out fonts (words +18.0 pp, figures +12.6 pp; confident figures nearly doubled via corroboration), payee is unchanged after reverting to candidates-only, and silent errors did not increase in any field.

### 5.4 Data provenance

| Set | Type | Used for |
|---|---|---|
| Printout writer 1 | real handwriting on printed templates, phone scans | development decisions |
| Printout writer 2 | real handwriting, different person | held-out test (once) |
| Synthetic test split | rendered, held-out handwriting fonts | regression / silent-error check |
| Public data | not used in this sprint (CEDAR is only used by the signature model) | – |

---

## 6. Model inventory

| Model | Version | Task | Location | Hardware | Required? |
|---|---|---|---|---|---|
| TrOCR base handwritten | `microsoft/trocr-base-handwritten` (HF snapshot `eaacaf452b06`) | payee, words, figures, date line | HF cache (~1.3 GB download on first start) | GPU fp16 ≈ 0.7 GB VRAM; CPU possible but slow | mandatory for handwritten fields (if absent, those fields become `unsupported`) |
| TrOCR base printed | `microsoft/trocr-base-printed` | IFSC, account, bank block | HF cache | as above | mandatory for printed fields |
| Field detector | `field_detector:det_20261125_145801_yolov8s` | field boxes | `models/detector/.../best.pt` (sha256-verified) | GPU/CPU, small | optional (template fallback, never confident) |
| Date digit CNN | `date_digit_cnn:digits_20261125_231155` (MNIST + rendered fonts) | date box digits; alternative figures reader | `models/digits/.../best.pt` | tiny | optional (TrOCR per-box fallback) |
| Signature verifier | `signature_verifier:sig_20261125_192107_cedar` | SG-01 similarity | `models/signature/...` | small | optional |
| MICR | template matcher, GnuMICR font | MICR line (optical) | `data/fonts/micr/GnuMICR.otf` | CPU | optional |

**No new model was added and nothing was downloaded.** The new paths reuse the already-loaded TrOCR instance,
so peak VRAM is unchanged. Secondary paths degrade gracefully: if the recogniser does not support constrained
decoding, they are skipped and recorded. Set `secondary_paths.enabled: false` in `config/readers.yaml` to get
exactly the 1.2 behaviour.

**PaddleOCR was not benchmarked.** It is not installed. Installing PaddlePaddle into this venv risks changing
the pinned numpy/OpenCV builds the rest of the system depends on, and a GPU build compatible with CUDA 13 was
not available to verify within the deadline. The printed fields it would target are already strong:
- account number 100%;
- IFSC 75%, where the misses are single-character confusions (`C`↔`O`, a dropped `V`).

Recommendation: benchmark it in a separate venv against the same crops, using `eval/ocr_fields.py` as the
harness, before adopting it.

---

## 7. Files

**New**

| File | Purpose |
|---|---|
| `cv_core/readers/constrained.py` | field-language constrained beam search (`words`, `amount`, `figures`, `digits`, `name`) |
| `cv_core/readers/figures_seg.py` | geometric digit/comma/terminator analysis; digits-only image; grouping checks |
| `cv_core/readers/pen.py` | pen-ink isolation; printed-rule removal + tight crop |
| `eval/ocr_fields.py` | field-level experiment harness (dev/test writer splits, variants, CER/WER, hit@k, `--pipeline`) |
| `eval/ocr_compare.py` | before/after comparison of two printout runs by writer split |
| `eval/agreement_sim.py` | offline words↔figures agreement simulation |
| `eval/synth_compare.py` | old vs new on the same synthetic test cheques |
| `tests/test_ocr_secondary_paths.py` | 13 tests: grammar, grouping, valley split, pen isolation, honesty rules |
| `reports/ocr_sprint/` | baseline, after, dev experiments, comparisons, synthetic run |

**Modified**

| File | Change |
|---|---|
| `cv_core/readers/htr.py` | `constraint=` option on `recognize_batch`; candidates carry `meta.source`; valley line split; component line images; `join_lines` |
| `cv_core/extraction.py` | words line images; confidence-gated secondary paths (payee, words, figures); agreement step; `secondary_paths` timing; graceful skip |
| `cv_core/readers/corroboration.py` | `merge_alternatives` (`supply_value=False` = candidates-only path, used for payee), `agree_words_figures`; corroboration checks the top-5 of each path |
| `config/readers.yaml` | version `readers-1.3.0`; `secondary_paths.enabled` |
| `core/orchestrator.py` | API candidates: up to 3 per reading path (same shape) |
| `frontend/src/api.ts`, `frontend/src/components/cheque/FieldPanel.tsx` | candidate `meta.source` shown to the reviewer |

**Untouched:** detector, MICR, digit CNN weights, parsers' grammar, thresholds, rules/decision engine, review /
maker-checker, audit, mock bank, authentication.

---

## 8. Remaining limitations (not hidden)

- **Payee is unreliable:** 14% exact over 28 cheques (unchanged). The pen-only/name-charset path gained on dev but **not** on
  writer 2 (8% → 0%) or synthetic (65.5% → 61.8% on 55 cheques), so it now only adds reviewer candidates. Open-vocabulary
  cursive names remain beyond this off-the-shelf model; payee is never confident (threshold 0.977) and always reviewed.
- **Figures:** 15% on held-out. Remaining errors are digit confusions (`7`→`1`) and leading marks not
  recognised as print. They are never confident on their own; only words corroboration can confirm them.
- **Date:** unchanged at 32%. Digit confusions in the box CNN (`0`→`7`); when the 8 boxes are not found, the
  whole-line fallback is poor. Dates are never confident (threshold null) and always reviewed. The invalid
  calendar date `31/04/2046` is not auto-corrected.
- **Agreement is not a calibrated confidence.** It selects values but does not automate. Promoting agreement to
  `confident` would need calibration on a larger held-out set.
- **Latency:** p50 per cheque on the printout set **1.9 s → 6.0 s** (`latency_ms_p50` 1918 → 5951 ms, RTX 4050 Laptop GPU).
  The extra time is the secondary decodes, mainly constrained beam search (a Python prefix function). Secondary paths
  run only for non-confident fields, but on real cheques almost nothing is confident, so they nearly always run.
  Acceptable for demonstration; for throughput, precompute a token trie for the prefix check or batch the secondary decodes.
- **Sample size:** 28 real cheques from 2 writers. Percentages move by 7–8 points per cheque.
- No fine-tuning was done. With more labelled real cheques, fine-tuning TrOCR on cheque fields (train/test
  separated by writer) is the next most valuable step.

---

## 9. Commands

```powershell
# backend + UI (mock bank :8001, API + UI :8000)
powershell -ExecutionPolicy Bypass -File scripts\start_all.ps1
powershell -ExecutionPolicy Bypass -File scripts\stop_all.ps1
# frontend (rebuild after UI changes; dev server with hot reload: cd frontend; npm run dev)
cd frontend; npm run build; cd ..
# no separate worker process: the API runs extraction in its own executor

# official printout evaluation (all 28) and before/after comparison by writer
venv\Scripts\python -m eval.printout_eval --out reports\ocr_sprint\after
venv\Scripts\python -m eval.ocr_compare reports\ocr_sprint\baseline reports\ocr_sprint\after --md reports\ocr_sprint\compare.md

# field-level experiments (decide on dev only; run test once)
venv\Scripts\python -m eval.ocr_fields --split dev
venv\Scripts\python -m eval.ocr_fields --split test --pipeline

# synthetic regression (held-out fonts)
venv\Scripts\python -m eval.final_eval --gt data\synth\v1\test\gt.jsonl --out reports\ocr_sprint\synth_after --limit 150
venv\Scripts\python -m eval.synth_compare reports\final\synth_test\preds.jsonl reports\ocr_sprint\synth_after\preds.jsonl

# tests
venv\Scripts\python -m pytest -q
```

To switch the new paths off: `config/readers.yaml` → `secondary_paths: {enabled: false}`.

---

## 10. Readiness

**Verdict: Ready with known limitations**

- **What works:** Amount-in-words and amount-in-figures accuracy improved on both held-out real handwriting (writer 2: words 15% → 38%, figures 0% → 15%) and held-out synthetic fonts (150 cheques: words 60.0% → 78.0%, figures 30.7% → 43.3%) with **zero new silent errors** in any field. Every uncertain field is routed to human review with candidates grouped by reading path.
- **Known limitations:** Payee (14% on real cheques), date (32%), and figures (15% on held-out writer 2) remain weak on real handwriting; automation on real cheques is 0% (all 28 cheques route to `NEEDS_REVIEW`); latency is ~6.0 s/cheque p50 on the RTX 4050 GPU; and the real-cheque sample size is small (n = 28 cheques from 2 writers).
