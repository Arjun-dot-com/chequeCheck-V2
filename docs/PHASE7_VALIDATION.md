# Phase 7 — Format-aware validation and decision engine

Date: 2026-12-02. Rules version **rules-1.4.0** (was 1.3.0). No frontend changes: the API result gains fields, and
nothing is removed.

## 1. Rule classification

Every rule now declares a **scope**. Scope and requirement appear on every check result and in every explanation.

### A. Universal (every cheque format)

| Rule | Check | Requirement | Hard |
|---|---|---|---|
| IQ-01 | image quality (blur, glare, resolution, skew) | required | step 1 |
| EX-01 | amount in words = amount in figures | required | ✔ (mismatch always reviewed by policy) |
| EX-02 | amount in words parses (Indian grammar) | required | |
| EX-03 | valid calendar date | required | |
| EX-04 | IFSC format + master lookup | optional | |
| EX-05 | MICR structure — **universal check with per-format accepted layouts** | required | |
| EX-07 | required regions present (payee, amounts, date, **signature**, MICR) | required | |
| RL-01 / RL-02 | stale / post-dated | required | RL-01 ✔ |
| RL-03 / RL-04 | alteration / bearer–crossing (no detector yet) | optional | |
| AC-01…AC-06 | account, leaf, stop, funds, Positive Pay, duplicate (paying mode) | required (AC-05 by amount) | AC-01/02/03/04/06 ✔ |
| SG-01 | signature verification (paying mode) | required | |
| TM-02 | behaviour vs history (paying mode) | optional | |
| FM-01 | cheque format identified | **required (new)** | |

The brief's universal checks map onto these rules as follows:
* Amount words vs figures: EX-01.
* Amount parsing: EX-02.
* Date validity: EX-03, RL-01, RL-02.
* Required-field availability: EX-07, plus the critical-field gate in step 4.
* Signature availability: EX-07 (signature region), plus SG-01 when paying.
* Image quality: IQ-01.

### B. CTS-2010-specific

| Rule | Check | Requirement |
|---|---|---|
| EX-06 | MICR bank code matches the IFSC bank. The table only covers the CTS-2010 (synthetic) banks; there is no authoritative table for real banks. | optional |
| CT-01 | CTS-2010 field arrangement: MICR is the bottom-most field, date is top-right, signature is above MICR on the right | optional |
| EX-05 parameter | accepted MICR layouts: `synthetic_v1` | — |

### C. IDRBT-specific

| Rule | Check | Requirement |
|---|---|---|
| ID-01 | the identified IDRBT bank layout matches the IFSC bank prefix (Axis UTIB, Canara CNRB, ICICI ICIC, Syndicate SYNB; public RBI codes) | optional |
| ID-02 | IDRBT field arrangement, using the same relations as CT-01, verified separately on IDRBT | optional |
| EX-05 parameter | accepted MICR layouts: `india_cts`, `india_cts_no_account` | — |

"Optional" means the check does not block when it cannot run. **If it runs and fails, the cheque still goes to review.**

## 2. Format-aware execution

The format family comes from FM-01's input, the stored format identification:
* `cts2010` or `idrbt` when the format was identified or chosen manually.
* `unknown` when no layout matched.
* `unavailable` when identification was not done. It is never guessed as CTS-2010.

| Rule scope × cheque family | Result |
|---|---|
| universal × any | runs |
| format-specific × same family | runs |
| format-specific × other known family | `not_applicable`: no effect on the decision or risk |
| format-specific × unknown / unavailable | `not_checked` ("cannot be selected"): never pass; FM-01 sends the cheque to review |

**No CTS-2010 positional rule is applied to IDRBT.** CT-01 is not applicable there. ID-02 is a separate rule that runs
only on IDRBT, and only because its relations were verified on IDRBT data (§4).

## 3. Outcomes and decision precedence

The outcomes are unchanged: `pass`, `fail_verified`, `fail_unverified`, `not_checked`, plus `not_applicable`.
* A failure is **verified only if every field it depends on is `confident`**. Otherwise it is `fail_unverified`.
* Positional checks (CT-01/ID-02) can never be verified, because box positions come from an uncalibrated detector.
* A failed ID-01 is verified only when the IFSC read is confident.

Precedence now follows the brief's 7 steps:

| Step | Trigger | Outcome |
|---|---|---|
| 1 | IQ-01 fails | RECAPTURE |
| 2 | a hard rule `fail_verified` | REJECTED (+ return reasons) |
| 3 | RL-02 post-dated `fail_verified` | ON_HOLD (+ release date) |
| 4 | uncertain critical field; required check `not_checked`; hard `fail_unverified`; any other failed check; SG-01 uncertain; **format not established (FM-01 not `pass`)** | NEEDS_REVIEW |
| 5 | AC-05 Positive Pay mismatch | NEEDS_REVIEW |
| 6 | risk band high | NEEDS_REVIEW |
| 7 | otherwise | APPROVED |

Changes from rules-1.3.0:
* Positive Pay moved from inside step 4 to its own step 5. Risk is now step 6 (was 5) and approval step 7 (was 6).
  Outcomes are unchanged; only the step numbers moved.
* **Unknown format cannot be approved.** FM-01 is required. Independently of configuration, step 4 sends any cheque
  without an FM-01 `pass` to review, and the approval step asserts it. A test proves this holds even if FM-01 is
  configured as optional or missing.
* `not_applicable` checks never trigger review and never add risk. Risk still comes only from SG-01, AC-05 and TM-02.

**Behaviour change to note:** a deployment without a format identifier now sends every cheque to review (FM-01
`not_checked`). Before, it approved on the CTS-2010 assumption. Extraction itself is unchanged.

## 4. Evidence that each format-specific assumption holds

`python -m eval.rule_applicability --run --report` → `reports/validation/applicability.json`. Dev/train data only:
CTS-2010 synthetic val (60) + printouts writer 1 (15), and IDRBT v2 train (62).

| Assumption | CTS-2010 | IDRBT |
|---|---|---|
| MICR layouts seen (and parsed cheque number = truth) | `synthetic_v1` 44/44 | `india_cts` 18/18 (cheque number = the leaf number in the source metadata) |
| MICR is the bottom-most detected field | 75/75 | 60/61 |
| date right of payee and above amount words | 74/74 | 43/43 |
| signature above MICR, right half | 75/75 | 49/50 |
| layout bank vs IFSC prefix | — | 45/45 |
| EX-06 bank-code table | 32/32 | no authoritative table → rule not applied |

Both IDRBT arrangement violations are **one leaf**. The detector placed the MICR box on the printed "valid for three
months" line and missed the real MICR band. Catching that is exactly what ID-02 is for.

The CTS-2010 and IDRBT MICR layouts differ (`synthetic_v1` vs `india_cts`). A CTS-2010-tuned layout check therefore
would have been wrong on IDRBT, which is why EX-05's accepted layouts are per format.

## 5. Explainability

Every check result now carries `scope`, `applicability` and `inputs`:
* `applicability` gives the scope, the cheque's family and the verification evidence, e.g.
  "IDRBT only; cheque format idrbt; verified: layout bank vs IFSC prefix consistent on 45/45 …".
* `inputs` is a snapshot of each field the check used: value, raw text, state, confidence, and source (detector or
  template fallback).

These are stored in the existing check-details JSON, so no DB migration is needed.

`GET /cheques/{id}` now also returns `explanation` (`validation/explain.py`):
* `format`: format, status, layout, selection.
* `decision`: outcome, step, **step meaning**, deciding rule, return reasons, release date, and `triggers`. Each
  trigger names its rule or field and says why, together with the full check: rule ID, outcome and its meaning,
  requirement, hard, scope, applicability, reason, evidence, and source field values with state and confidence. For
  a critical-field trigger, it gives the field's value, state and confidence instead.
* `checks_by_scope`: every check, grouped into universal, CTS-2010 and IDRBT.
* `summary`: required/optional not-checked lists, not applicable, and failed.

Results stored before this phase lack the new keys. The explanation then falls back to the `depends_on` fields' current values.

## 6. Examples

`python -m eval.decision_examples` writes [docs/examples/decisions/](examples/decisions/README.md). There are 12 cases
with fictional field values, run through the real engine:

| case | outcome | step |
|---|---|---|
| CTS-2010 all confident | APPROVED | 7 |
| IDRBT all confident (EX-06, CT-01 not applicable) | APPROVED | 7 |
| layout not identified | NEEDS_REVIEW (FM-01) | 4 |
| blurred image | RECAPTURE | 1 |
| CTS-2010 confident stale date | REJECTED (RL-01) | 2 |
| IDRBT confident future date | ON_HOLD (RL-02) | 3 |
| IDRBT stale date but date uncertain | NEEDS_REVIEW (RL-01 unverified) | 4 |
| words ≠ figures, figures uncertain | NEEDS_REVIEW (EX-01) | 4 |
| IDRBT Axis layout with a Canara IFSC | NEEDS_REVIEW (ID-01 verified) | 4 |
| MICR not found | NEEDS_REVIEW | 4 |
| paying: Positive Pay amount differs | NEEDS_REVIEW (AC-05) | 5 |
| paying: everything passes | APPROVED | 7 |

## 7. Tests

`tests/test_phase7_validation.py` (24 tests, some parametrised) covers:
* Every rule has a scope and applicability text, and the scope sets match §1.
* CTS-2010 rules are not applicable on IDRBT, and vice versa.
* Format-specific rules are `not_checked` on unknown or unavailable formats.
* A randomised check (300 cases) confirms that an unknown, unavailable or missing format is never approved.
* Clean CTS-2010 and clean IDRBT cheques are approved.
* Format-specific failures: ID-01 mismatch (verified vs unverified), EX-05 layout not seen on the format, arrangement
  violation never verified, template-fallback boxes ignored.
* Uncertain fields: an amount mismatch with uncertain figures goes to review, not rejection. A stale date rejects only
  when confident. A post-dated cheque is held only when the date is confident.
* Missing fields: each critical field missing on both formats goes to review. With all fields uncertain, no
  field-dependent rule can be `fail_verified`.
* A required check that cannot run triggers review; an optional one does not. `not_applicable` adds no risk.
* Explanations contain rule, outcome, evidence, inputs, applicability, return reason and uncertain-field detail.

`tests/test_decision_table.py` was updated to the 7 steps, with new cases for an unknown format, an unavailable format
(with FM-01 configured optional) and a missing FM-01.

Updated existing tests, each following a deliberate change:
* The e2e fake now identifies CTS-2010 and has realistic box positions; the old fake put every field at the same box.
* FM-01 is now required.
* The unavailable-identifier test now expects review.
* The account-rule tests pass the CTS-2010 format, because EX-06 is CTS-scoped.

Full suite: **416 passed**.

## 8. Known limitations
* **IDRBT MICR reads are rarely usable:** 18/62 train leaves parsed. MICR is a critical field, so most IDRBT cheques
  still go to review. That is correct but not efficient; the cause is MICR reading on IDRBT scans (Phase 5).
* `india_cts_no_account` is accepted for IDRBT based on Phase 5 observations. It was not seen on the v2 train split.
* The arrangement rules depend on detector boxes. They catch misplacements but cannot prove a leaf's authenticity.
* ID-01 needs an automatically identified layout. When the format was chosen manually there is no layout, so ID-01
  reports `not_checked` (optional).
* There is no authoritative MICR bank-code table for real banks, so EX-06 is not applied to IDRBT. Adding one needs an
  RBI source.
* Positive Pay, signature and account rules are universal, but the IDRBT dataset has no bank records. They are exercised
  only with the mock bank (CTS-2010 synthetic accounts).
