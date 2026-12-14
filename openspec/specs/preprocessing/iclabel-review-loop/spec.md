# preprocessing/iclabel-review-loop Specification

## Purpose

补齐 ICLabel / ICA 审查闭环：明确区分模型建议与用户最终确认选择，支持全部保留、应用前理由审阅、按 `ica_fit_fingerprint` 持久化审计与重开恢复，以及输入变化后的自动失效。

## Requirements

### Requirement: Model recommendations and user selections are stored and presented distinctly
The system SHALL persist `recommended_exclude_components` and `user_excluded_components` as separate fields bound to `ica_fit_fingerprint`, together with classifier version, ONNX Runtime version, `ICLabelNet.onnx` SHA-256, rule version, component probabilities, and fit parameters.

#### Scenario: User rejects all model recommendations or overrides selection
- **WHEN** a user clicks "全部保留" or modifies component checkboxes and confirms selection
- **THEN** `user_excluded_components` records the user's exact selection without mutating `recommended_exclude_components`, and reopening the same `ica_fit_fingerprint` restores `user_excluded_components`

### Requirement: Stale fingerprints are rejected after preprocessing inputs change
The system SHALL reject persisted decision writes with `409 ICA_REVIEW_FINGERPRINT_STALE` when the target `ica_fit_fingerprint` is not present or has been invalidated for the recording.

#### Scenario: Preprocessing input or recording invalidation invalidates cached ICA model
- **WHEN** a client posts a decision for a missing or invalidated `ica_fit_fingerprint`
- **THEN** the API returns HTTP 409 with code `ICA_REVIEW_FINGERPRINT_STALE`

### Requirement: ICA application requires a saved matching user decision
Continuous ICA application SHALL require an explicit selection and fit fingerprint matching the recording-bound saved decision and recoverable reviewed model, including when a prepared source is cached. It SHALL NOT fit a replacement model or automatically apply recommendations when confirmation is absent. Preview-window and entropy endpoints SHALL return HTTP 409 with `ICA_REVIEW_REQUIRED`, `ICA_REVIEW_DECISION_MISMATCH`, or `ICA_REVIEW_MODEL_EXPIRED` for these conditions.

#### Scenario: Missing confirmation or changed selection blocks application
- **WHEN** an ICA application request lacks a saved matching decision or its reviewed model has expired
- **THEN** preprocessing is blocked before a prepared-cache lookup; recommendations are never substituted
- **AND** an explicitly confirmed empty list preserves all components

### Requirement: Desktop confirmation is published only after successful persistence
The desktop SHALL await a matching backend decision acknowledgment before enabling the pending selection. Failed disk writes SHALL leave the previously acknowledged decision unchanged in memory and on disk.

#### Scenario: Save failure or input change during save cannot activate pending components
- **WHEN** decision persistence fails, the acknowledgment mismatches, or analysis inputs change while saving
- **THEN** the pending selection is not applied and failures are displayed; late responses cannot restore an invalidated selection
