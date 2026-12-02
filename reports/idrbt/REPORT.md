# Phase 2 — IDRBT dataset inspection and preparation

Produced by `python -m eval.idrbt_inspect`. Numbers come from `reports/idrbt/summary.json` (same run).
No model was trained and the OCR pipeline was not modified in this phase.

---

## 1. Dataset inventory

| Item | Value |
|---|---|
| Archive | `datasets/idrbt/raw/idrbt_dataset.zip`, 569,759,665 bytes, 114 entries; CRC check **ok** (kept unmodified) |
| Images | **112** TIFF; all readable; **0** exact duplicates; **0** near-duplicates (dHash distance ≤ 6) |
| Format | TIFF, uncompressed (`raw`), RGB, 3 channels, single frame, **300 DPI** |
| Size | 2365–2387 × 1065–1100 px = **200–202 × 90–93 mm** (the CTS-2010 leaf is 202 × 92 mm); all landscape |
| Sharpness (Laplacian variance) | min 393, median 1911, max 2255. Flatbed scans, much sharper than the phone photos |
| Mean brightness | 208–231 (bright, evenly lit) |
| Banks | Axis **87**, Canara **10**, ICICI **8**, Syndicate **7** |
| Metadata | `DATA.xlsx`: sheet "cheque data" (112 rows); a second sheet with 14 pens (7 blue, 7 black) and the writers |
| Writers | ids 1–9; each cheque has **two** writers, writer 1 (10–14 cheques each) and writer 2 (10–15 each) |

Per-image details (dimensions, DPI, sha256, dHash, sharpness, brightness, label presence):
`datasets/idrbt/metadata/inventory.csv`.

## 2. Structure

```
datasets/idrbt/                       (git-ignored: real account numbers and names)
  raw/idrbt_dataset.zip               original archive, unmodified
  images/Cheque NNNNNN.tif            112 source images, original file names (extracted, not renamed or converted)
  metadata/DATA.xlsx                  original spreadsheet (extracted as-is)
  metadata/inventory.csv              generated: technical inventory per image
  metadata/pens.csv                   generated: pen id -> pen name, ink colour
  annotations/labels.csv              generated: per-cheque transcriptions, derived amount, QA flags
  README.md                           local notes
reports/idrbt/                        REPORT.md, summary.json (committed); *.jpg sheets (git-ignored: show real data)
```

Inside the ZIP the layout is `IDRBT Cheque Image Dataset/300/*.tif` plus `IDRBT Cheque Image Dataset/DATA.xlsx`.
The folder name `300` matches the 300-DPI resolution.

**Image ↔ label mapping:** spreadsheet column "CHEQUE NO" = the number in the file name = the cheque serial printed
in the MICR band (checked visually on 4 cheques). Excel dropped leading zeros (`083654` → `83654`); the utility
restores them. After that, **112/112 rows match 112/112 images**.

## 3. What ground truth exists

**IDRBT is an alteration dataset.**
- Every cheque was filled in by writer 1 with pen 1.
- Writer 2 then **added** text with a different pen.

Example, cheque 309135:

| | Payee | Amount in words | Amount in figures |
|---|---|---|---|
| Writer 1 wrote | "Anil verma" | "twenty five thousand" | "25000" |
| Writer 2 added | "bhaskar" | "one lakh" | "1" |
| Cheque now reads | **"Bhaskar Anil Verma"** | **"one lakh Twenty Five Thousand"** | **"₹ 1,25000/-"** |

| Annotation type | Available? | Count | Notes |
|---|---|---:|---|
| Image-level metadata | **yes** | 112 | bank, writer ids, pen ids; ink colour via `pens.csv` |
| Handwritten transcriptions | **yes, partial** | 112 | payee, amount in words and amount in figures, **per writer** (not per field position). **No date transcription** |
| Derived final amount (after alteration) | **derived** | 97 consistent / 15 flagged | rule: writer-2 text is *prepended* to writer-1 text in words and figures; accepted only when words and figures then agree (checked with the project's own parsers) |
| Final payee string | **no** | 0 | writer 2 adds before *or* after, sometimes without a space ("KiranK.", "Verma Anil Rao"), so it is not derivable from the sheet |
| Pen-ink annotations | **yes, per writer** | 112 | which pen wrote which text; **all 112 cheques use the same ink colour for both writers** (different pen models). Not per-pixel |
| Field bounding boxes | **no** | 0 | must be created (detector predictions plus human correction) before any detector training or field-level evaluation |
| Printed-field transcriptions | **no** | 0 | IFSC, account number and bank address are not labelled (they are printed on the leaf; only the cheque number is known, from the file name) |
| Signature annotations | **no** | 0 | signatures are present on the leaves but not labelled; no genuine/forged information |
| Date labels | **no** | 0 | dates are visible (e.g. 25/01/2016, 12/09/2009) but not labelled |

Nothing was fabricated: unlabelled fields are left empty in `labels.csv`, and flags are reported, not corrected.

## 4. Visual comparison with CTS-2010

Generated sheets (local, git-ignored): `reports/idrbt/samples_by_bank.jpg`, `cts2010_template_on_idrbt.jpg`,
`idrbt_vs_cts2010.jpg`.

| Aspect | IDRBT (real leaves) | Our CTS-2010 synthetic | Our printout photos |
|---|---|---|---|
| Capture | flatbed scan, 300 DPI, flat, no perspective | rendered, then augmented (rotation, perspective, JPEG, noise) | phone scan, ~130–170 DPI |
| Leaf size | 200–202 × 90–93 mm | 202 × 92 mm | printed templates |
| Background | bank security patterns, tints (yellow Axis, blue Canara/ICICI, green Syndicate), watermarks | light guilloche pattern | plain |
| Print | real logos, Hindi + English labels, address block, barcode strip (Axis), "SAN"/branch codes | fictional banks, English only | fictional banks |
| IFSC | real codes (e.g. `UTIB…`, `CNRB…`, `ICIC…`, `SYNB…`), **position varies by bank** (under the address, top right, header) | fictional `X…` codes in a fixed position | fixed position |
| Date | 8 boxes, top right — same as CTS-2010 | 8 boxes | 8 boxes |
| MICR | real `⑈serial⑈ code⑆ account⑈ tc` order (= our `india_cts` layout); **Canara leaves appear to omit the 6-digit account field** | `synthetic_v1` | `synthetic_v1` |
| Handwriting | 9 real writers, two hands per field (alteration), blue/black ballpoint and gel | held-out fonts | 2 real writers |

**CTS-2010 template regions drawn on one leaf per bank:**
- **Fit reasonably:** payee, amount in words, amount in figures, date, MICR band.
- **Do not fit:** IFSC (printed elsewhere on every bank), account number (Axis/ICICI boxes sit lower and further
  left), signature (sits lower), bank block (logo size varies).
- **Consequence:** the template fallback can only serve the handwritten and MICR fields. Printed fields need
  detection or per-bank profiles.

## 5. Missing-data report

| Check | Result |
|---|---|
| Unreadable or corrupt images | none (CRC ok; all decode with PIL and OpenCV) |
| Images without a label row / rows without an image | none / none (after restoring leading zeros) |
| Duplicates | none |
| Writer-2 cell not in "payee,words,figures" form | 4 rows (309082, 309114, 309119, 083660) |
| Writer-1 words ≠ writer-1 figures (labelling slips) | 2 rows (309150: "twenty lakhs fourty thousand" vs 204000; 083660: "twenty five lakhs" vs 25000000) |
| Words do not parse as labelled (real misspellings or joins: "lack/lacks", "ningthy", "tencrores", "SIXLACK") | 7 rows |
| Prepend rule does not give matching words/figures (scale insertions such as "ONE LAKH" → "ONE CRORE ONE LAKH") | 5 rows |
| **Total rows needing manual verification** | **15 / 112** (Axis 12, ICICI 1, Syndicate 1, Canara 1) |
| Not labelled at all | dates, printed fields, signatures, bounding boxes, final payee string |

## 6. Recommendations for using IDRBT

1. **Treat IDRBT as a separate format and evaluation group.** Never average its numbers with CTS-2010 synthetic or
   printout numbers; report per bank (Axis dominates at 78%).
2. **Do not use it as detector training data yet.** It has no boxes. First generate box *proposals* with the current
   detector, have a person correct them, and only then train. With 112 images, fine-tuning a copy of the detector is
   feasible, but only with splits **by writer and by bank**, keeping some banks or writers fully held out.
3. **Use it now for evaluation of the amounts:**
   - **97 cheques** with a consistent derived amount → exact paise accuracy for words and figures;
   - the writer-1 values → "original amount" comparisons;
   - payee only at token level (both name parts must appear), because the full string is not derivable.
4. **Use it for alteration (RL-03) research, carefully.**
   - Every cheque is altered and the pen of each hand is known, but both hands use the **same ink colour**.
   - Colour-based detection will not work here; stroke or pen-texture features might.
   - There are **no unaltered controls**, so it cannot measure false-alarm rates on its own.
5. **Evaluation clock:** written dates are 2009–2016. Use a per-cheque presentation clock (as `eval/final_eval.py`
   does) and presenting mode. In paying mode the real accounts do not exist in the mock bank, so account checks must
   be `not_checked`, never `pass`.
6. **Printed fields:** real IFSCs need the real IFSC master file (`data/ifsc/IFSC.csv`, optional) for lookups.
   Account numbers are real, so mask them in every report and UI.
7. **Privacy:**
   - the images contain real account numbers and printed account-holder names;
   - the spreadsheet contains contributors' names;
   - keep everything under the git-ignored `datasets/`; generated files carry writer *ids* only;
   - never send images to external services.
8. **Resolve the 15 flagged rows** by viewing the images (the flags say what to check) before using them for scoring.
   Keep corrections in a separate `annotations/corrections.csv` with reviewer initials and a reason, never in
   `labels.csv`.

## 7. Commands

```powershell
# full run: extract (idempotent), inventory, labels, report summary, visual sheets  (~1 min)
venv\Scripts\python -m eval.idrbt_inspect
# images already extracted / no visual sheets
venv\Scripts\python -m eval.idrbt_inspect --no-extract
venv\Scripts\python -m eval.idrbt_inspect --no-extract --skip-visuals
# custom archive location
venv\Scripts\python -m eval.idrbt_inspect --zip D:\path\to\idrbt_dataset.zip
# tests (no dataset needed)
venv\Scripts\python -m pytest tests\test_idrbt_inspect.py -q
```

---

## Proposed plan for Phase 3 — format identification and multi-format architecture

1. **Format model.** Introduce `ChequeFormat = "cts2010_synthetic" | "idrbt" | "unknown"`. Use a bank sub-profile for
   IDRBT (axis, canara, icici, syndicate). Store `format`, `format_confidence` and `format_evidence` on the cheque.
   These are additive columns with default `cts2010_synthetic`, so existing rows and responses keep working.
2. **Format identification without OCR.** Use cheap, explainable evidence:
   - leaf size and DPI;
   - dominant background tint;
   - template correlation of the logo/header band per bank;
   - the MICR layout (`synthetic_v1` vs `india_cts`) once read.

   Output is a format plus evidence. **Unknown formats fall back to the current CTS-2010 path** and are recorded as
   `unknown`, never forced.
3. **Profiles per format and bank.** Use `config/profiles/<format>[_<bank>].yaml` with the same schema as
   `cts2010.yaml`. The IDRBT bank profiles are built from 2–3 measured leaves per bank and checked on the others.
   The template fallback is still never confident.
4. **API and UI.** Optional `format` on upload: `auto` by default; an explicit value is recorded as user-asserted.
   The detected format and evidence appear on the cheque page and in the PDF. `frontend/vercel.json` needs no change
   unless a new path is added.
5. **Tests and acceptance.**
   - unit tests for format identification on CTS synthetic, printout and IDRBT images;
   - acceptance: **≥ 95% correct format on all 112 IDRBT images and the synthetic test split, with "unknown" rather
     than a wrong format when unsure**;
   - CTS-2010 regression run unchanged (`eval.final_eval --limit 150`, silent errors not increased).
6. **Out of scope for Phase 3:** detector retraining, OCR changes, rules changes and Users/attribution. Those are
   Phases 5, 7 and 8.
