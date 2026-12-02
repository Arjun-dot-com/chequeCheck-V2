# Phase 4 — Common cheque field representation

One schema for every cheque format, so CTS-2010 and IDRBT cheques can share the downstream OCR, validation,
reporting and decision components. No model was trained and no reader was changed.

## Design: a canonical view, not a new storage format

- The readers already store a complete `ReadResult` per field per run: raw output, normalised value, state, genuine
  confidence, candidates, reader ids and every provenance step.
- `core/canonical.py` builds a **canonical record** over that data.
- Because it is a view:
  - **no database migration is needed**;
  - records processed before Phases 3 and 4 are readable (checked on the existing `data/app.db`: 2 cheques, 3 runs,
    0 provenance problems);
  - existing API responses are unchanged.
- New read-only endpoint: `GET /cheques/{id}/canonical?run=n` (any signed-in role). It is already covered by the
  Vercel `/cheques/:path*` rewrite.

## Canonical fields (always all 17, always with a status)

| Field | Source | How |
|---|---|---|
| `bank_name`, `bank_branch` | bank block (TrOCR-printed) | line 1 = bank name, remaining lines = branch; a one-line read leaves the branch **unset** (not guessed) |
| `ifsc`, `account_number` | printed readers | direct |
| `micr_line` | MICR reader (optical) | direct |
| `cheque_number`, `micr_code` | from `micr_line` | derived; a MICR line that does not parse never yields a confident value; "magnetic ink not verified" is stated |
| `payee` | TrOCR-handwritten (+ secondary candidates) | `raw_text` keeps the original spelling, `value` is normalised |
| `amount_words`, `amount_figures` | handwriting readers | `raw_text` keeps the written text, `value` is **integer paise** |
| `amount_paise` | derived from both amounts | equal → that value (confident only if both reads are confident); **different → no value** ("EX-01 decides"); one read only → uncertain, "not corroborated" |
| `date` | digit CNN / TrOCR | ISO value **only after calendar validation**; raw text always kept; invalid dates (e.g. 31/04) are never repaired |
| `signature_image` | detector region | value = crop sha256 and path; status `uncertain` (no calibrated localisation threshold); never an authenticity claim |
| `signatory_name`, `crossing_status`, `bearer_status`, `alteration_regions` | no reader yet | `unsupported`, with the reason |

**Statuses:**

| Status | Meaning |
|---|---|
| `confident` | the reader's value met a calibrated threshold |
| `uncertain` | a value or attempt exists but is not trusted |
| `not_detected` | the field region was not found |
| `unsupported` | no reader exists yet (a capability gap, not a failure) |
| `not_applicable` | the field genuinely does not exist on that format. Only set from `config/canonical_fields.yaml`, which currently lists **nothing**: every field exists on both formats |
| `not_checked` | the field applies but was **not read for this cheque**, e.g. "extraction was not run: image quality failed (RECAPTURE)" or "no ifsc result recorded" |

Missing information can therefore never look like a successful read.

**Per-field information:**
- `raw_text`, `value`;
- `box` in original-image coordinates;
- `confidence` (model score or `None`, never invented);
- `calibration`, `source_format`;
- `extracted_at` (the EXTRACTED stage time of that run);
- `reasons`;
- `provenance`.

## Provenance chain

Each field's `provenance` lets a reviewer trace the final value back to every source:

| Source | Recorded as |
|---|---|
| original image | `image_sha256` |
| field crop | `crop_sha256` (= sha256 of the stored PNG), `crop_path` |
| detector | `region_source` (detector / template fallback), detector model, score, threshold, fallback profile version |
| OCR reader | `readers` (model ids), `chosen_candidate_source` (primary or which secondary path) |
| normalisation | parser steps, fuzzy corrections, normalisation of the chosen candidate; the names of all `steps` in order |
| human corrections | `corrections`: who, when, why, and the **previous value, state and confidence**. The corrected run is a new run, and run 0 is never overwritten |
| derived fields | `derived_from` |

`verify_provenance(record, image_path, original)` checks that:
- the image file hashes to the recorded sha256;
- every crop file exists and hashes to its `crop_sha256`;
- every extracted field names its reader and detection source;
- every human correction has an author, a reason, and a previous value equal to the original model output.

## Examples (same schema, both formats)

Produced with `python -m eval.canonical_examples`, which runs the real extractor with format identification and
per-format profiles, then verifies provenance (0 problems for both):

- [docs/examples/canonical_cts2010_synthetic.json](examples/canonical_cts2010_synthetic.json)
  - 5 confident, 8 uncertain, 4 unsupported;
  - words (₹654) ≠ figures (₹7,10,354), so `amount_paise` has **no value**.
- [docs/examples/canonical_idrbt.json](examples/canonical_idrbt.json)
  - a real Canara cheque, identified as `idrbt`: 11 uncertain, 2 not_detected (account number and signature, which
    have no IDRBT template fallback), 4 unsupported;
  - the MICR record does not parse: Canara leaves omit the account field (Phase 5 work);
  - account number and all handwritten text are **masked in the file only**, because the cheque is real.

## Tests (`tests/test_canonical.py`, 13 tests; full suite 365 passed)

- **Shape:** all 17 fields are always present with a valid status; unsupported fields carry reasons and no value.
- **Missing, optional and not-applicable:**
  - a missing reader result gives `not_checked` with a reason;
  - RECAPTURE makes every field `not_checked`;
  - `not_applicable` is set only from config;
  - `not_detected` is preserved.
- **Normalisation:**
  - original payee spelling and amount text are kept beside normalised values;
  - money is an int;
  - an invalid date is never repaired.
- **`amount_paise`:** equal and confident, equal and uncertain, different, one read only, none.
- **Derived fields:** MICR-derived and bank-block-derived; a one-line bank block leaves the branch unset.
- **Signature:** a region, never an authenticity claim.
- **Provenance:**
  - the full chain is present;
  - **tampering is detected** (changed crop, changed image, missing reader id).
- **End to end through the API:**
  - upload, then canonical record, then a reviewer corrects the amount in words and the cheque number;
  - the corrected run shows author, reason and the previous value, with confidence `None` for the human value;
  - run 0 is unchanged;
  - `verify_provenance` confirms each previous value equals the original output;
  - a forged previous value is caught;
  - an unknown cheque returns 404.

## Compatibility

- No database change was needed.
- Existing endpoints return exactly what they did.
- Older records work: format shows as "not recorded".
- The canonical schema is versioned (`canonical-cheque-1.0.0`).

## Commands

```powershell
venv\Scripts\python -m eval.canonical_examples        # regenerate + verify the two example records
venv\Scripts\python -m pytest tests\test_canonical.py -q
# API:  GET /cheques/{id}/canonical?run=0    (Authorization: Bearer <token>)
```

## Not done in this phase

- Readers for `signatory_name`, crossing, bearer and alteration regions.
- Parsing Canara-style MICR lines.
- Using the canonical record inside the PDF report or the UI. The rules engine still reads its existing field views;
  switching consumers over is a later step.
