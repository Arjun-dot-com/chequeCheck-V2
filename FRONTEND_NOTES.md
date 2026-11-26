# Frontend Integration Notes — V1 legacy `/scan` contract (historical)

> **V1-historical.** This file documents the **legacy V1 `POST /scan`** contract only; the "Success
> response" and "Validation behavior" sections were updated for the V2 legacy adapter. It is **not** the V2
> API: V2 requires login (JWT, role checks on every endpoint, `/scan` is `bank_admin`-only), stores cheques,
> and returns decisions — see `README.md`, `docs/V2_PHASE4_5.md` and `docs/V2_PHASE6.md`.

Original V1 text: the CV service processes uploads in memory/local temporary storage and returns field
extraction plus visual comparison flags. (V1 did not authenticate users, settle payments, or return an
approval/rejection decision — V2's main API does authenticate and decide.)

## Base URL

Local development uses:

```text
http://127.0.0.1:8000
```

CORS currently allows every origin for development. Restrict `allow_origins`
to the deployed frontend origins before production.

## `GET /health`

Response:

```json
{
  "status": "ok",
  "pipeline_ready": true
}
```

`pipeline_ready: false` means at least one startup dependency failed. Common
causes are missing YOLO/SNN checkpoints, missing Python dependencies, or a
TrOCR download/cache problem. The frontend should disable scanning and show a
temporary service-unavailable message.

## `POST /scan`

Send `multipart/form-data` with these fields:

| Field | Required | Accepted extensions | Purpose |
|---|---:|---|---|
| `file` | Yes | `.png`, `.jpg`, `.jpeg`, `.pdf` | Cheque image; only page one of a PDF is processed |
| `reference_signature` | No | `.png`, `.jpg`, `.jpeg` | Genuine account-holder signature reference |
| `reference_amount` | No | `.png`, `.jpg`, `.jpeg` | Visual reference of the expected cursive amount |

Only one cheque is accepted per request. Uploaded files are assigned random
server-side names and removed after processing.

### Browser example

```js
const form = new FormData();
form.append("file", chequeInput.files[0]);

if (signatureInput.files[0]) {
  form.append("reference_signature", signatureInput.files[0]);
}

if (amountReferenceInput.files[0]) {
  form.append("reference_amount", amountReferenceInput.files[0]);
}

const response = await fetch("http://127.0.0.1:8000/scan", {
  method: "POST",
  body: form,
});

const payload = await response.json();
if (!response.ok) {
  throw new Error(payload.detail ?? "Cheque processing failed");
}
```

Do not set `Content-Type` manually when sending `FormData`; the browser must add
the multipart boundary.

## Success response (`200`)

The top-level object contains `status`, `extracted_data`, `validation` and
`input_sha256` (V2 legacy adapter — see `cv_core/pipeline.py`):

```json
{
  "status": "success",
  "extracted_data": {
    "micr_code": {"value": "500211012", "confidence": 81.3, "state": "confident",
                  "calibration": "synthetic_only", "note": "optical read; magnetic ink not verified"},
    "date": {"value": "2016-08-30", "confidence": 74.0, "state": "uncertain", "calibration": "synthetic_only"},
    "payee": {"value": "K. Rajesh Gowd", "confidence": 63.5, "state": "uncertain", "calibration": "synthetic_only"},
    "amount": {"value": "1,50,000/-", "confidence": 88.2, "state": "uncertain", "calibration": "synthetic_only",
               "amount_paise": 15000000},
    "cheque_number": {"value": "309074", "confidence": 81.3, "state": "confident", "calibration": "synthetic_only",
                      "note": "from optical MICR read"},
    "bank_name": {"value": "", "confidence": null, "state": "not_detected", "calibration": "none"}
  },
  "validation": {
    "is_signed": null,
    "amount_tamper_flag": null,
    "payee_tamper_flag": null,
    "checks": [
      {"name": "signature_match", "outcome": "not_checked", "requirement": "required", "reason": "no reference signature supplied"},
      {"name": "amount_visual_match", "outcome": "not_checked", "requirement": "optional", "reason": "..."},
      {"name": "payee_match", "outcome": "not_checked", "requirement": "optional", "reason": "no reference payee in this API"}
    ]
  },
  "input_sha256": "…"
}
```

### Extracted-field behavior

- Every field has `value` (string, `""` when there is no usable read), `confidence`
  (number 0–100 = the reader's own model score, or `null`), `state`
  (`confident | uncertain | not_detected | unsupported`) and `calibration`.
- `confidence` is a model score, **not** a probability of being correct. Only
  `state == "confident"` means the score passed a threshold — and thresholds are
  currently calibrated on **synthetic** data only (`calibration: "synthetic_only"`).
  Display uncertain fields as needing human review.
- `amount.amount_paise` is the parsed amount as integer paise (never a float).
- `micr_code` / `cheque_number` come from an *optical* read of the printed E-13B
  characters. Nothing verifies magnetic ink.

### Validation behavior

- A flag is `null` whenever its check did not run; the reason is in
  `validation.checks[*]` with `outcome: "not_checked"`. Never treat `null` /
  `not_checked` as passed or as low risk.
- `is_signed` (when the SNN weights and a reference signature are available) means the
  extracted signature was visually similar to the reference under an uncalibrated
  SNN threshold; failures are `fail_unverified`, not proof of forgery.
- `payee_tamper_flag` is always `null`: the API has no payee-reference input.
- These are visual similarity signals, not legal or financial fraud verdicts.

## Error responses

Errors use FastAPI's standard shape:

```json
{
  "detail": "Human-readable error message"
}
```

| Status | Meaning | Suggested UI behavior |
|---:|---|---|
| `400` | Unsupported filename extension or missing required upload | Show an inline upload error |
| `422` | Multipart field is missing or malformed | Check the form field names |
| `500` | Corrupt image or unexpected inference failure | Show a retry/change-image message |
| `503` | One or more models failed during application startup | Disable scanning and show service unavailable |

## UX recommendations

- Allow preview, rotation, and cropping before upload.
- Apply a client-side size limit; the backend currently validates extensions,
  not upload byte size.
- Use a generous timeout. CPU inference runs YOLO, several TrOCR generations,
  and optional SNN comparisons, and is serialized server-side to limit peak
  memory use.
- Do not poll `/health` continuously. Check on application load and before a
  retry after a `503`.
- Treat a blank field as "not detected," not as an API failure.
- Do not describe a visual mismatch as confirmed fraud.

## Current backend stack

FastAPI, OpenCV, Ultralytics YOLOv8, PyTorch, Hugging Face Transformers with
Microsoft TrOCR, and a shared Siamese neural network.
