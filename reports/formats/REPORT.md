# Phase 3 — Multi-format cheque identification

What was built, why this design, and the measured evidence. Numbers come from `reports/formats/format_eval.json` and
`reports/formats/detector_coverage.json` (same runs). No OCR reader was changed and no neural model was trained.

---

## 1. Formats

| Format | Meaning | Path |
|---|---|---|
| `cts2010_synthetic` | the project's CTS-2010-style leaves (synthetic generator and printed templates; fictional banks) | **unchanged original path** |
| `idrbt` | real bank leaves from the IDRBT dataset (Axis, Canara, ICICI, Syndicate layouts) | shared pipeline + IDRBT fallback profile |
| `unknown` | no known layout matches confidently | shared pipeline, **detector boxes only** (no template guesses), **routed to review** |

Note: IDRBT leaves are themselves CTS-2010 cheques (they print "CTS-2010"). The distinction is *layout family*, not
standard compliance.

## 2. Architecture decision: one shared detector (option A), with format-specific profiles

**Evidence.** The existing detector, trained only on synthetic leaves, was run unchanged on all 112 IDRBT images
(`python -m eval.detector_coverage`):

| Class | IDRBT detected | IDRBT median score | Synthetic detected | Synthetic median score |
|---|---:|---:|---:|---:|
| date | 100% | 0.95 | 100% | 0.95 |
| bank block | 100% | 0.91 | 100% | 0.92 |
| MICR line | 96% | 0.82 | 100% | 0.85 |
| amount in figures | 83% | 0.79 | 100% | 0.92 |
| signature | 83% | 0.83 | 100% | 0.92 |
| account number | 82% | 0.88 | 100% | 0.91 |
| amount in words | 80% | 0.52 | 100% | 0.89 |
| payee | 72% | 0.61 | 100% | 0.91 |
| IFSC | 100% | 0.85 | 100% | 0.88 |

Visual inspection of one leaf per bank showed that **"detected" is not "correct"** on IDRBT:
- Canara: "payee" was placed on the signature.
- ICICI: "IFSC" was placed on "VISA CARD".
- Words boxes cut off the first words on ICICI and Syndicate.
- The CTS template fallback put IFSC, account number and signature in the wrong places on every bank.

**Decision.**
- **A — one detector**, later fine-tuned on synthetic data plus human-corrected IDRBT boxes, and evaluated per format.
  - Both families share the CTS-2010 structure, and transfer is already partial.
  - IDRBT has only 112 images and no boxes, so a separate detector (B) would be trained on about 100 images, overfit,
    double the VRAM and loading time, and double the maintenance.
- Format-specific behaviour lives where it is cheap and safe: **template-fallback profiles** per format, the format
  record, a review rule, and per-format evaluation.
- No detector was trained in this phase (fine-tuning needs boxes; that is Phase 5/6).

Interim safety for IDRBT (`config/profiles/idrbt.yaml`):
- fallback **only** for regions that fit all four banks: payee, amount in words, amount in figures, date, MICR;
- IFSC, account number, signature and bank block have **no** fallback, so they stay `not_detected` rather than being
  read from a wrong crop. Verified on a real Canara leaf: account number and signature are now `not_detected` instead
  of wrong crops.

## 3. Format identification method (`cv_core/formats/identify.py`)

It does not read bank names, use file names or run OCR. Evidence is the **printed layout**:

1. **Deskew** with the pipeline's own `prepare_image`, then locate the leaf (paper contour, else the whole image).
2. **Fingerprint** the printed **header band** of the leaf (top 20%, left 70%: logo, bank block, IFSC line; date boxes
   and handwriting lines excluded) as a 160×22 grid of **edge strength** (gradient magnitude). Edge strength is robust
   to tint, brightness and ink colour. A 3-value background-tint vector is added.
3. **Compare** against a **reference index** using shift-tolerant correlation (±6 cells) minus tint distance:
   - IDRBT: 2 leaves per bank;
   - synthetic: 3 *train-split* leaves for each of the 10 fictional banks.
4. **Decide:** the nearest layout's format **only if** similarity ≥ `min_similarity` **and** margin over the best
   layout of the *other* format ≥ `min_margin`; otherwise `unknown`.

**Confidence is not invented.** The record carries the raw nearest-neighbour similarity, the margin, the thresholds,
the top-5 layouts and the reasons. These are measurements, not probabilities.

**Version and integrity.** The index is a versioned artefact (`models/formats/format-index-20261202.npz`), registered in
`models/registry.json` as task `format_identifier` with its sha256, and verified before loading, like every model. It
is git-ignored and shipped through `scripts/package_models.ps1`.

**Thresholds** were chosen on the **dev split only** (`--explore`):
- the grid search gave 0 wrong-format results at min_similarity 0.575 and min_margin 0.125;
- min_similarity was then raised to **0.600** so that it exceeds the dev maximum similarity to the *other* format
  (0.584). When a layout family is missing from the index, the margin can't protect, so similarity is the only
  safeguard against labelling an unknown layout as a known one.

## 4. Results on held-out data (`python -m eval.format_eval --build --min-sim 0.600 --min-margin 0.125`)

| Test set | n | Correct format | Unknown | **Wrong format** | Bank/layout also correct |
|---|---:|---:|---:|---:|---:|
| IDRBT held-out leaves | 51 | 47 (92%) | 4 | **0** | 47 / 47 |
| Synthetic **test** split (held-out handwriting fonts) | 200 | 197 (98.5%) | 3 | **0** | 128 / 197 |
| Printout phone photos (capture shift, never seen) | 28 | 28 (100%) | 0 | **0** | 17 / 28 |

The synthetic fictional banks share near-identical headers apart from colour, so bank-level matching within the
synthetic family is weaker. Only the *format* is used downstream.

**Unknown-format tests (leave a whole format out of the index):**

| Index built without | Images of that format | Came out `unknown` | **Misclassified as the other format** |
|---|---:|---:|---:|
| IDRBT references | 51 | 51 | **0** |
| Synthetic references | 228 | 228 | **0** |

Unknown layouts are therefore **never silently treated as CTS-2010** (nor as IDRBT). Three of the four IDRBT
"unknown" cases had a synthetic layout as their nearest match (similarity 0.37–0.39), and were correctly refused.

**Cost:** about 0.23 s fingerprint + 0.26 s comparison per image on CPU. No GPU, no new dependency.

## 5. Unknown and manual handling

| Situation | Format record | Processing | Rule **FM-01** | Decision effect |
|---|---|---|---|---|
| identified | `status=identified`, layout, similarity, margin, thresholds, index version | CTS: original call; IDRBT: IDRBT profile | pass | none |
| not identified | `status=unknown` + reasons | detector boxes only, no template fallback | **fail_unverified** | → **NEEDS_REVIEW** |
| chosen at upload, agrees or auto was unsure | `status=manual`, `selection=manual`, automatic prediction kept | that format's path | pass (reason names the manual choice) | none |
| chosen at upload, **contradicts a confident automatic result** | as above | chosen format's path | **fail_unverified** | → **NEEDS_REVIEW** |
| identifier not loaded or failed | `status=unavailable` | **original CTS-2010 behaviour** | not_checked (optional) | none |

The last row keeps a deployment that lacks the index file working exactly as before, instead of sending every
cheque to review. The health endpoint then lists `format_identifier` as degraded.

**Audit and attribution:**
- `cheque.received` records the requested format.
- `cheque.format_identified` (actor `system`) records the result and its evidence.
- `cheque.format_selected` (actor = **the uploader**) records a manual choice together with the automatic prediction.

## 6. What changed

| Area | Change |
|---|---|
| `cv_core/formats/identify.py` (new) | fingerprint, reference index (save/load/sha256), identifier, `manual()`, `unavailable()` |
| `cv_core/formats/profiles.py` (new), `config/profiles/idrbt.yaml` (new) | fallback profile per format; detector-only profile for unknown |
| `cv_core/field_detector.py`, `cv_core/extraction.py` | optional `profile` / `fallback_profile` argument; `None` = the original behaviour |
| `core/components.py` | optional `format_identifier` component with health status |
| `core/db.py` | `Cheque.format`, `format_requested`, `format_info` (additive columns, auto-migrated; old rows show "not recorded") |
| `core/orchestrator.py` | identify once (run 0) before extraction; audit events; profile selection; format passed to rules; returned by `GET /cheques/{id}` |
| `api/main.py` | `POST /cheques` accepts `format=auto|cts2010_synthetic|idrbt` (400 otherwise); `GET /cheques` rows include `format` |
| `validation/rules_catalogue.py`, `rules_base.py`, `engine.py`, `config/rules.yaml` (1.3.0) | FM-01 rule; `cheque_format` in the rule context; FM-01 optional |
| Frontend | upload format selector (Auto-detect / CTS-2010 / IDRBT); "Cheque format" evidence card on the cheque page; FM-01 in findings ("Cheque format" group) |
| `eval/detector_coverage.py`, `eval/format_eval.py` (new) | evidence and evaluation scripts |
| `tests/test_formats.py` (new) | 12 tests (below) |

No new API path was added, so `frontend/vercel.json` is unchanged.

## 7. Tests (`tests/test_formats.py`, 12 tests; full suite 352 passed)

- **Toy layouts:**
  - known layouts are identified;
  - an unregistered layout returns `unknown`;
  - results carry measurements, thresholds and the index version;
  - the index round-trips with its sha256.
- **Manual selection** keeps the automatic evidence; an invalid format is rejected.
- **Profiles per format:**
  - CTS-2010 uses `None`, i.e. the original path;
  - IDRBT has no bank-specific fallback;
  - unknown is detector-only.
- **FM-01:** all six outcomes (identified, unknown, unavailable, none recorded, manual agreeing, manual contradicting).
- **Real images, both formats** (skipped if the data is absent): held-out IDRBT leaves are never `cts2010_synthetic`,
  and synthetic test leaves are never `idrbt`.
- **End to end through the API:**
  - an unknown format gives NEEDS_REVIEW;
  - an identified CTS-2010 cheque still gives APPROVED, as before;
  - a manual choice is attributed to the uploader in the audit log, and a contradiction is flagged;
  - an unavailable identifier keeps the original behaviour;
  - an invalid format returns 400.

## 8. Limitations

- References are few (2 per IDRBT bank). New leaf designs from the same banks, or other banks, will be `unknown`.
  That is safe, but adding them needs a rebuild with new references (`--build`, then `--register`).
- 4 of 51 IDRBT test leaves came out `unknown`, mostly Axis scans whose leaf is offset inside the scan. They go to
  review; no wrong format was produced.
- A manual override is only possible at upload. There is no post-upload "change format and reprocess" action yet.
- The PDF report does not show the format yet, and `scripts/ui_preview_server.py` has no identifier (it shows
  "identifier unavailable").
- **Deployment:** the Hugging Face Space needs the index file and the updated registry. Until then it runs with
  `status=unavailable`, which is the original behaviour.

## 9. Commands

```powershell
venv\Scripts\python -m eval.detector_coverage --n 112                 # detector evidence per format (~2 min, GPU)
venv\Scripts\python -m eval.format_eval --explore                     # dev distributions + threshold grid
venv\Scripts\python -m eval.format_eval --build --min-sim 0.600 --min-margin 0.125 [--register]
venv\Scripts\python -m pytest tests\test_formats.py -q
```

`--register` adds a new registry entry and activates it, retiring the previous index. The index version is date-based,
so registering twice on the same day is refused; rebuild without `--register` to re-evaluate.
