# Design

## Context

`IcaReviewCache` currently persists `<fingerprint>-ica.fif` and `<fingerprint>.meta.json` under `<storage_dir>/<recording_id>/`. `compute_recording_ica_fit_fingerprint` hashes recording identity, channels, sampling rate, sample count, filter band, bad channels, artifact rejection, EOG/ECG references, and classifier/model hashes, while excluding `ica_exclude_components`.

## Goals / Non-Goals

**Goals:** Persist user-confirmed ICA decisions alongside the verified model metadata; separate model suggestions from user overrides; allow one-click rejection of all recommendations; surface per-component reasons before apply; reject stale fingerprints cleanly.
**Non-Goals:** Re-implementing ICLabel inference, changing classification thresholds, or altering existing continuous ICA application formulas.

## Decisions

- Store `<fingerprint>.decision.json` next to `<fingerprint>.meta.json` inside `IcaReviewCache`. Recording invalidation (`invalidate_recording`) removes the recording directory, invalidating both models and decisions together.
- Validate `user_excluded_components` against the cached model's `component_scores` length (`422` on out-of-range index) and require `<fingerprint>.meta.json` to exist (`409 ICA_REVIEW_FINGERPRINT_STALE` if missing).
- Keep `recommended_exclude_components` and `user_excluded_components` as distinct fields alongside `override_added_components` and `override_removed_components`.
- In `IcaReviewDialog`, add a "全部保留" action and a pre-apply summary line listing selected components with their ICLabel classification/probability (or EOG/ECG correlation) and a Brain-component warning if any `brain` IC is selected.

## Risks / Trade-offs

- [Decision save fails transiently over HTTP] -> Desktop `ConfirmIcaSelectionAsync` awaits a matching backend acknowledgment before publishing the selection. Transport failure, stale/mismatched acknowledgment, cancellation or input changes never activate the pending selection; errors are visible and the user may retry.
- Continuous preprocessing checks the recording-bound saved selection and reviewed model before any prepared-cache lookup, and rechecks the actual input fingerprint at execution. Application never fits a replacement model or substitutes recommendations for a missing selection. An explicit empty selection means confirmed keep-all.
- Decision persistence writes the atomic disk record before updating the in-memory decision. A failed disk write retains the prior acknowledged decision in both stores.
- `artifact-removal-application-v9-confirmed-ica` invalidates outputs produced under automatic recommendation application; the numerical fit identity remains independent of the application version.
