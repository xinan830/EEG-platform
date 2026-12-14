# Tasks

## 1. Backend persisted ICA review decision & API
- [x] 1.1 Add `save_review_decision` and `get_review_decision` to `IcaReviewCache` storing `<fingerprint>.decision.json` with separate `recommended_exclude_components`, `user_excluded_components`, overrides, classifier/model hashes, component probabilities, and fit parameters.
- [x] 1.2 Attach `saved_decision` to `inspect_recording_ica_components` when matching `ica_fit_fingerprint` exists, and add `POST` / `GET` `/api/recordings/{recording_id}/preprocessing/ica-review-decision` endpoints with `404` / `409` / `422` semantics and audit logging.

## 2. Desktop review dialog & ViewModel loop
- [x] 2.1 Add `IcaReviewDecisionRequest`, `IcaReviewDecisionRecord`, `IcaReviewDecisionResponse`, and `SavedDecision` contract/API client methods.
- [x] 2.2 Add "全部保留" action, pre-apply reason summary, Brain-component caution, and `SavedDecision` restoration in `IcaReviewDialog` and `ReviewPreprocessingViewModel`.

## 3. Verification
- [x] 3.1 Verify persistence, override separation, stale fingerprint `409` rejection, recording invalidation, and WPF dialog state in targeted backend and desktop tests.

## 4. Review findings: confirmation is an application prerequisite
- [x] 4.1 Gate all continuous ICA preparation (including cache hits) on a matching recording/model-bound saved user selection; remove recommendation fallback and automatic fitting from the application pipeline.
- [x] 4.2 Publish desktop selections only after a verified save acknowledgment; expose failures and reject late acknowledgments after input changes. Make disk/memory decision publication atomic.
- [x] 4.3 Verify missing confirmation, keep-all, override mismatch, expired models, disk/transport failure and late acknowledgment with targeted backend/desktop regressions.
