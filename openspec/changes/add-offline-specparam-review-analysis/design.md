## Context

Offline preprocessing already owns source identity, units, channel projection, filtering and artifact intervals. The panel should consume that shared source and keep scientific fitting in the backend.

## Decisions

- Fit a requested recording-time interval only. Compute Welch PSD in V internally, convert PSD to µV²/Hz once for specparam, and return explicit time, frequency, model and library provenance.
- Support fixed and knee aperiodic modes and reject fit bands incompatible with the selected preprocessing filters or notch. Omit rejected or non-finite Welch segments rather than inventing values.
- Exclude channels whose labels explicitly identify ECG/EKG, EOG, EMG, SpO2, heart rate or respiration. Do not infer the role of ambiguous labels such as numeric channel names.
- Build the exponent topomap only from successful, quality-qualified channels with validated electrode coordinates and sufficient scalp coverage. Normalize coordinate keys case-insensitively; report unavailable instead of extrapolating across inadequate coverage.
- Keep channel selection, fit summaries, visualizations and exports in the Review presentation layer. The panel is an analysis aid, not a clinical classification.

## Validation

Use analytic synthetic spectra and artifact-boundary fixtures for numerical behavior, typed HTTP tests for request/response semantics, desktop tests for panel behavior, and a real EDF run to verify channel filtering, fit completion and spatial projection.
