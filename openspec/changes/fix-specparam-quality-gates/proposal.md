# Proposal

## Why

The spectral decomposition service now recovers fixed and knee aperiodic parameters on controlled signals, but auxiliary channels, channel-scoped artifact annotations, peak confidence and sparse topomap geometry can still produce misleading EEG results. These behaviors need explicit scientific contracts and regression coverage before the panel is relied on for quantitative review.

## What Changes

- Define channel identity and artifact-scope rules for Specparam input selection.
- Separate aperiodic-fit quality from periodic-peak quality and mark failed channel fits invalid.
- Gate scalp interpolation on authoritative electrode positions and actual spatial coverage.
- Add deterministic noise, oscillation, auxiliary-channel, artifact-scope and geometry regression tests.
- Increment the Specparam algorithm version so results identify the revised quality semantics.

## Capabilities

### New Capabilities
- `analysis/specparam-spectral-decomposition`: Defines Specparam channel eligibility, quality, peak and provenance behavior.

### Modified Capabilities
- `analysis/eeg-topomap`: Refines spatial eligibility and interpolation coverage requirements for Specparam exponent maps.

## Impact

Backend changes affect the Specparam service, scientific primitive, response contract and tests. Desktop changes consume per-channel quality and updated response metadata. Existing endpoint consumers must handle the current response contract and the new algorithm version. No stored signal or database migration is required. The change does not claim clinical validation; thresholds are engineering gates checked against deterministic synthetic signals.

## Compatibility and Migration

The existing endpoint remains the sole current endpoint. The desktop client is updated with the response contract in the same change. Results generated under the old algorithm version remain distinguishable by their recorded version; newly computed results use the incremented version.

## Non-Goals

- Replacing the Welch or specparam fitting implementations.
- Establishing clinical interpretation thresholds from synthetic data.
- Adding an independent spectral peak significance method without evidence and validation.
