
## 6. What the numbers say (analysis)

* **CTS-2010 did not regress.** Every reading metric on the synthetic test set and on the printouts is identical between
  the baseline commit and the current tree: exact matches, confident-wrong counts, CER and WER. The Phase 3–8 changes
  (format identification, IDRBT fallback profiles, IFSC parser, MICR layout, format-aware rules) left CTS-2010 readings
  untouched. The detector is the same model in both versions.
* **IDRBT:**
  * IFSC is better: 43 → 46/50, from the Phase 5 parser fix.
  * Amount in figures is **worse: 12 → 9/45.** All three losses are Axis leaves where the detector found no figures
    box. The baseline then used the CTS-2010 template, which happened to cover the digits. The current version uses the
    IDRBT layout template (Phase 3, `config/profiles/idrbt.yaml`), whose figures box is about 100 px narrower and clips
    them. Found on the test split, so it is **reported, not tuned**.
  * Six account-number fields now report "not detected" instead of a read. Exact matches are unchanged (44/50), so these
    are fields the baseline read from the wrong (CTS-2010) position and got wrong anyway.
* **No unsafe approvals in either version:** 0 cheques approved with a wrong critical value, on every dataset. No
  cheque was approved at all in these runs. Every test cheque went to review, which is safe but not efficient. The
  reasons are mostly uncertain fields and words/figures disagreements.
  * Caveat: "today" was fixed at 2026-12-02 for reproducibility, so many synthetic cheques are stale (RL-01) by that
    date. That applies equally to both versions and does not affect the reading metrics.
* **Handwriting is the bottleneck everywhere:**
  * Synthetic figures: 51/120 exact. Words: 94/120.
  * Printouts: payee 1/13, figures 2/13, date 5/12.
  * IDRBT words: 4/45.
  * Printed fields are strong: synthetic IFSC 116/120, synthetic account 119/120, printout account 13/13.
* **Confident-but-wrong reads** (the dangerous kind): 2 synthetic amount-in-words, 2 synthetic IFSC, 1 synthetic account
  number; none on the printouts or IDRBT. None led to an approval: other fields or rules sent each of those cheques to review.
* **Regression scenarios (real app):** all 17 met their expectations, and none was approved.
  * Blur and 15° rotation → recapture.
  * Text page → format unknown → review.
  * Invalid date 31/04 → never normalised to a valid date.
  * Composited amount mismatch → review, never auto-rejected.
  * The upside-down CTS-2010 leaf is identified as CTS-2010: right family, orientation not handled. The pipeline still
    did not approve it.
* **Performance and system measurements:**
  * Single runs on one laptop GPU; not repeated, so ±10–20 % differences are within run-to-run variation.
  * Current: 5.2 s per synthetic cheque vs 3.9 s for the baseline, and 7.5 vs 8.2 s on IDRBT.
  * Peak GPU memory is the same in both versions (about 1.6 GB allocated).

## 7. Recommended next steps
1. **IDRBT figures template.** Re-derive the IDRBT fallback-profile `amount_figures` region from IDRBT **train**
   leaves (it is too narrow for Axis), then re-test once on the test split.
2. **Handwritten figures** are the weakest field on every dataset. Collect human-verified figure crops (annotation
   workflow, Phase 6) before considering any fine-tuning; evaluate on held-out writers only.
3. **Human ground truth for IDRBT.** Use `python -m dataio.annotate` to add dates, human boxes and verified IFSC/account
   values. Until then, IDRBT date accuracy and detection accuracy remain unevaluated.
4. **Orientation.** Detect 180°-rotated leaves before format identification (the upside-down case).
5. **The two Phase 6 candidate-detector errors** (words box missing trailing words; a truncated account number marked
   confident) remain open, and the candidate stays inactive.
6. **A larger test set.** IDRBT has 50 test cheques, 45 of them Axis; Canara/ICICI/Syndicate have 2/2/1. Per-bank
   conclusions for those three banks are not possible yet.
7. **Repeat timing runs** (3+) before drawing performance conclusions; record GPU clocks and temperature.
