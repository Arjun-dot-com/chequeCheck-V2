# Demo verification — 2026-11-26

Real models + mock bank over HTTP + today's date. *Intended* = the outcome the SYSTEM should reach on its own
(rules-1.2.0: every words/figures mismatch is intended to go to review, never auto-REJECTED). *Automatic* = decision
with no human. Where the cheque went to review, a reviewer confirms the true values of the non-confident fields and
proposes the human target; a checker (different user) approves where required. *After review* = the final outcome
(the system is never forced: a proposal it disagrees with on hard rules is refused and reported).

| case | mode | intended (system) | automatic (deciding rule) | auto ok | human target | after review (final) | ok |
|---|---|---|---|---|---|---|---|
| approved | presenting | APPROVED | NEEDS_REVIEW (field:date) | NO | APPROVED | APPROVED | yes |
| review_words_ne_figures_large | presenting | NEEDS_REVIEW | NEEDS_REVIEW (EX-01) | yes | REJECTED | REJECTED | yes |
| review_words_ne_figures | presenting | NEEDS_REVIEW | NEEDS_REVIEW (EX-01) | yes | REJECTED | REJECTED | yes |
| rejected_stale | presenting | REJECTED | NEEDS_REVIEW (RL-01) | NO | REJECTED | REJECTED | yes |
| on_hold_postdated | presenting | ON_HOLD | NEEDS_REVIEW (field:date) | NO | ON_HOLD | ON_HOLD | yes |
| rejected_stop_payment | paying | REJECTED | REJECTED (AC-03) | yes | — | — | — |
| review_signature_missing_reference | paying | NEEDS_REVIEW | NEEDS_REVIEW (SG-01) | yes | — | — | — |
| review_positive_pay_mismatch | paying | NEEDS_REVIEW | NEEDS_REVIEW (field:payee) | yes | — | — | — |

Field states per case (automatic run):

- **approved**: {'payee': 'confident', 'amount_words': 'confident', 'amount_figures': 'confident', 'date': 'uncertain', 'account_number': 'confident', 'micr_line': 'confident'} — key checks {'EX-01': 'pass', 'RL-01': 'pass', 'RL-02': 'pass', 'AC-03': 'not_applicable', 'AC-05': 'not_applicable', 'SG-01': 'not_applicable'} — reviewer proposed APPROVED; system on confirmed values: APPROVED
- **review_words_ne_figures_large**: {'payee': 'confident', 'amount_words': 'confident', 'amount_figures': 'uncertain', 'date': 'uncertain', 'account_number': 'confident', 'micr_line': 'confident'} — key checks {'EX-01': 'fail_unverified', 'RL-01': 'pass', 'RL-02': 'pass', 'AC-03': 'not_applicable', 'AC-05': 'not_applicable', 'SG-01': 'not_applicable'} — reviewer proposed REJECTED; system on confirmed values: NEEDS_REVIEW; checker (different user) approved
- **review_words_ne_figures**: {'payee': 'confident', 'amount_words': 'confident', 'amount_figures': 'uncertain', 'date': 'uncertain', 'account_number': 'confident', 'micr_line': 'confident'} — key checks {'EX-01': 'fail_unverified', 'RL-01': 'pass', 'RL-02': 'pass', 'AC-03': 'not_applicable', 'AC-05': 'not_applicable', 'SG-01': 'not_applicable'} — reviewer proposed REJECTED; system on confirmed values: NEEDS_REVIEW; checker (different user) approved
- **rejected_stale**: {'payee': 'confident', 'amount_words': 'confident', 'amount_figures': 'confident', 'date': 'uncertain', 'account_number': 'confident', 'micr_line': 'confident'} — key checks {'EX-01': 'pass', 'RL-01': 'fail_unverified', 'RL-02': 'pass', 'AC-03': 'not_applicable', 'AC-05': 'not_applicable', 'SG-01': 'not_applicable'} — reviewer proposed REJECTED; system on confirmed values: REJECTED; checker (different user) approved
- **on_hold_postdated**: {'payee': 'confident', 'amount_words': 'confident', 'amount_figures': 'confident', 'date': 'uncertain', 'account_number': 'confident', 'micr_line': 'confident'} — key checks {'EX-01': 'pass', 'RL-01': 'pass', 'RL-02': 'fail_unverified', 'AC-03': 'not_applicable', 'AC-05': 'not_applicable', 'SG-01': 'not_applicable'} — reviewer proposed ON_HOLD; system on confirmed values: ON_HOLD
- **rejected_stop_payment**: {'payee': 'confident', 'amount_words': 'confident', 'amount_figures': 'confident', 'date': 'uncertain', 'account_number': 'confident', 'micr_line': 'confident'} — key checks {'EX-01': 'pass', 'RL-01': 'pass', 'RL-02': 'pass', 'AC-03': 'fail_verified', 'AC-05': 'pass', 'SG-01': 'not_checked'}
- **review_signature_missing_reference**: {'payee': 'confident', 'amount_words': 'confident', 'amount_figures': 'confident', 'date': 'uncertain', 'account_number': 'confident', 'micr_line': 'confident'} — key checks {'EX-01': 'pass', 'RL-01': 'pass', 'RL-02': 'pass', 'AC-03': 'pass', 'AC-05': 'pass', 'SG-01': 'not_checked'}
- **review_positive_pay_mismatch**: {'payee': 'uncertain', 'amount_words': 'confident', 'amount_figures': 'confident', 'date': 'uncertain', 'account_number': 'confident', 'micr_line': 'confident'} — key checks {'EX-01': 'pass', 'RL-01': 'pass', 'RL-02': 'pass', 'AC-03': 'pass', 'AC-05': 'fail_unverified', 'SG-01': 'fail_unverified'}
