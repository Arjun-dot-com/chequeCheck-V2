# Demo verification — 2026-11-25

Real models + mock bank over HTTP + today's date. *Auto* = decision with no human. Where the automatic decision
is not the intended one, a reviewer confirms the true values of the non-confident fields and the decision the system
computes on those confirmed values is shown (the system is never forced).

| case | mode | intended | automatic (deciding rule) | auto ok | after reviewer confirmation | ok |
|---|---|---|---|---|---|---|
| approved | presenting | APPROVED | NEEDS_REVIEW (field:amount_figures) | NO | APPROVED | yes |
| rejected_words_ne_figures | presenting | REJECTED | NEEDS_REVIEW (EX-01) | NO | REJECTED | yes |
| review_words_ne_figures | presenting | NEEDS_REVIEW | NEEDS_REVIEW (EX-01) | yes | — | — |
| rejected_stale | presenting | REJECTED | NEEDS_REVIEW (RL-01) | NO | REJECTED | yes |
| on_hold_postdated | presenting | ON_HOLD | NEEDS_REVIEW (field:amount_figures) | NO | ON_HOLD | yes |
| rejected_stop_payment | paying | REJECTED | NEEDS_REVIEW (AC-01) | NO | REJECTED | yes |
| review_signature_missing_reference | paying | NEEDS_REVIEW | NEEDS_REVIEW (AC-01) | yes | — | — |
| review_positive_pay_mismatch | paying | NEEDS_REVIEW | NEEDS_REVIEW (field:payee) | yes | — | — |

Field states per case (automatic run):

- **approved**: {'payee': 'confident', 'amount_words': 'confident', 'amount_figures': 'uncertain', 'date': 'uncertain', 'account_number': 'confident', 'micr_line': 'confident'} — key checks {'EX-01': 'pass', 'RL-01': 'pass', 'RL-02': 'pass', 'AC-03': 'not_applicable', 'AC-05': 'not_applicable', 'SG-01': 'not_applicable'} — proposal accepted
- **rejected_words_ne_figures**: {'payee': 'confident', 'amount_words': 'confident', 'amount_figures': 'uncertain', 'date': 'uncertain', 'account_number': 'confident', 'micr_line': 'confident'} — key checks {'EX-01': 'fail_unverified', 'RL-01': 'pass', 'RL-02': 'pass', 'AC-03': 'not_applicable', 'AC-05': 'not_applicable', 'SG-01': 'not_applicable'} — proposal accepted (checker required)
- **review_words_ne_figures**: {'payee': 'confident', 'amount_words': 'confident', 'amount_figures': 'uncertain', 'date': 'uncertain', 'account_number': 'confident', 'micr_line': 'confident'} — key checks {'EX-01': 'fail_unverified', 'RL-01': 'pass', 'RL-02': 'pass', 'AC-03': 'not_applicable', 'AC-05': 'not_applicable', 'SG-01': 'not_applicable'}
- **rejected_stale**: {'payee': 'confident', 'amount_words': 'confident', 'amount_figures': 'uncertain', 'date': 'uncertain', 'account_number': 'confident', 'micr_line': 'confident'} — key checks {'EX-01': 'pass', 'RL-01': 'fail_unverified', 'RL-02': 'pass', 'AC-03': 'not_applicable', 'AC-05': 'not_applicable', 'SG-01': 'not_applicable'} — proposal accepted (checker required)
- **on_hold_postdated**: {'payee': 'confident', 'amount_words': 'confident', 'amount_figures': 'uncertain', 'date': 'uncertain', 'account_number': 'confident', 'micr_line': 'confident'} — key checks {'EX-01': 'pass', 'RL-01': 'pass', 'RL-02': 'fail_unverified', 'AC-03': 'not_applicable', 'AC-05': 'not_applicable', 'SG-01': 'not_applicable'} — proposal accepted
- **rejected_stop_payment**: {'payee': 'confident', 'amount_words': 'confident', 'amount_figures': 'uncertain', 'date': 'uncertain', 'account_number': 'uncertain', 'micr_line': 'confident'} — key checks {'EX-01': 'pass', 'RL-01': 'pass', 'RL-02': 'pass', 'AC-03': 'not_checked', 'AC-05': 'pass', 'SG-01': 'not_checked'} — proposal accepted (checker required)
- **review_signature_missing_reference**: {'payee': 'confident', 'amount_words': 'confident', 'amount_figures': 'uncertain', 'date': 'uncertain', 'account_number': 'uncertain', 'micr_line': 'confident'} — key checks {'EX-01': 'pass', 'RL-01': 'pass', 'RL-02': 'pass', 'AC-03': 'not_checked', 'AC-05': 'pass', 'SG-01': 'not_checked'}
- **review_positive_pay_mismatch**: {'payee': 'uncertain', 'amount_words': 'confident', 'amount_figures': 'uncertain', 'date': 'uncertain', 'account_number': 'confident', 'micr_line': 'confident'} — key checks {'EX-01': 'pass', 'RL-01': 'pass', 'RL-02': 'pass', 'AC-03': 'pass', 'AC-05': 'fail_unverified', 'SG-01': 'fail_unverified'}
