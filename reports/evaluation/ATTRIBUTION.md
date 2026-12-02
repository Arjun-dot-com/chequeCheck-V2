# Phase 9 — User-attribution test report

## A. Real pipeline (eval/p9_system.py, scenario cheque `cts2010_clean_2`)

| requirement | result |
|---|---|
| Original uploader is retained | PASS |
| Receiver (review start) is recorded | PASS |
| Reviewer identity is recorded (proposal) | PASS |
| Checker identity is recorded | PASS |
| Human corrections retain original values | PASS |
| User roles captured at the time | PASS |
| Audit history persists across an application restart | PASS |
| Hash chain verifies after restart | PASS |
| Historical records cannot be silently altered (DB refuses UPDATE) | PASS |
| Identity cannot be spoofed via the request body (422) | PASS |
| Maker cannot check own proposal - Bank Admin holding both permissions (409) | PASS |
| Receiver role cannot act as checker (403) | PASS |
| Report export recorded under the person | PASS |

Roles recorded per stage: {'Uploaded': 'uploader', 'Review started': 'reviewer', 'Field corrected': 'reviewer', 'Reviewed': 'reviewer', 'Checked': 'checker', 'Final decision': 'checker', 'Report exported': 'auditor'}

## B. Automated test suite (pytest, fakes for the models)

| test | result |
|---|---|
| `test_phase8_identity::test_each_action_is_attributed_to_the_authenticated_individual` | PASS |
| `test_phase8_identity::test_snapshots_keep_history_understandable_after_profile_changes` | PASS |
| `test_phase8_identity::test_forged_or_altered_tokens_are_rejected` | PASS |
| `test_phase8_identity::test_role_and_status_changes_apply_immediately_to_existing_tokens` | PASS |
| `test_phase8_identity::test_permissions_on_user_management` | PASS |
| `test_phase8_identity::test_maker_cannot_be_their_own_checker` | PASS |
| `test_phase8_identity::test_audit_history_cannot_be_edited_and_legacy_rows_are_not_backfilled` | PASS |
| `test_phase8_identity::test_manual_format_override_is_recorded_and_reprocesses` | PASS |
| `test_phase8_identity::test_format_override_cannot_release_a_cheque_from_review` | PASS |
| `test_phase8_identity::test_report_export_and_login_are_attributed` | PASS |
| `test_phase9_eval::test_error_rates_and_normalisation` | PASS |
| `test_phase9_eval::test_checker_flags_silent_approval_and_accepts_honest_outcomes` | PASS |
| `test_phase9_eval::test_checker_scenario_specific_properties` | PASS |
| `test_phase9_eval::test_attribution_persists_across_application_restart` | PASS |
| `test_audit_chain::test_update_and_delete_refused_by_database` | PASS |
| `test_audit_chain::test_chain_verifies` | PASS |
| `test_audit_chain::test_payload_tamper_detected` | PASS |
| `test_audit_chain::test_delete_and_rehash_detected` | PASS |
| `test_audit_chain::test_store_blob_content_addressed` | PASS |

19/19 passed.
