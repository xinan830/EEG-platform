## Why

Authorized full-recording HTTP replay exposes entropy and PAC returning HTTP 500
after successful computation: both routes pass three positional arguments to
`AuditService.record`, whose third and later arguments are keyword-only. Existing
API tests use unrestricted no-op audit callbacks and miss the production contract.

## What Changes

- Use request id as the audit correlation argument and explicit recording_id and parameters keywords.
- Exercise real SQLite AuditService in both existing API regression tests and verify persisted identity and parameters.
- Add a repeatable isolated real-recording replay utility and record exact stage evidence and remaining gates.
- Correct the strict clean-segment path so amplitude peak-to-peak QC uses the same finite-run, analysis-band signal semantics as ordinary inspection while muscle QC continues to use broadband data.
- Re-run the previously unavailable clean-segment analyses after the QC correction and record coverage, stability, and scientific-validation limits separately.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `analysis/eeg-entropy-complexity-map`: successful computation persists a correctly correlated audit event.
- `analysis/phase-amplitude-coupling`: successful computation persists a correctly correlated audit event.
- `signal/preprocessing`: amplitude and muscle artifact detectors receive distinct, explicitly scoped signals; strict rejection SHALL NOT interpret slow baseline drift or out-of-analysis-band energy as an all-recording amplitude artifact.

## Impact

Backend routes and preprocessing, targeted API/scientific tests, private real-recording validation tool. No scientific metric formula, reference, time/unit/channel order, public request/response schema, WebSocket or WPF change. The internal QC signal scope and detection identity change; previous prepared artifacts and ICA confirmations must not be reused. Business files stay below 400 lines. Rollback restores the prior detector identity and the demonstrated strict-path false rejection.
