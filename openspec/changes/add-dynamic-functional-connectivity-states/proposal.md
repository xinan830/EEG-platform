# Proposal

## Why

The platform can calculate a functional-connectivity matrix for one interval, but it cannot show how those matrices change over time or group recurring network patterns. A bounded, provenance-complete dynamic-state analysis extends the existing PLV, debiased squared wPLI, and magnitude-squared coherence capability without presenting ordinary sliding-window clustering as a named literature-specific method.

## What Changes

- Add a backend dynamic-connectivity analysis over an explicit absolute recording-time interval, with configurable metric, frequency band, window length, step, clustering state count, and random seed.
- Reuse the current scientific functional-connectivity implementation for each valid window; require consistent channel ordering and reject invalid windows rather than inventing a state across gaps.
- Cluster upper-triangle connection features with Euclidean KMeans, report state-average matrices, window labels, occupancy, occurrence, duration estimates, transitions, candidate-K silhouette diagnostics, and multi-seed ARI stability with full parameter provenance.
- Add a Review panel for the time-state ribbon, state matrices, transition probabilities, quality coverage, and CSV export.
- Label states as data-driven identifiers. Do not map them to fixed brain mechanisms or call the implementation FCμstates.

## Capabilities

### New Capabilities

- `analysis/dynamic-connectivity-states`: Sliding-window network matrices, quality and time semantics, clustering, transitions, stability, and provenance.
- `desktop/dynamic-connectivity-review`: Review presentation, navigation, state selection, and export of dynamic connectivity results.

### Modified Capabilities

- `analysis/eeg-connectivity`: Align artifact rejection with the explicit preprocessing policy, expose complete static provenance, and version the clarified estimator semantics.

## Impact

- Backend: new typed request/response, scientific orchestration, bounded result cache, and `POST /api/recordings/{recording_id}/connectivity/states`.
- Desktop: a new Review panel and API client using existing recording, montage, and preprocessing snapshots.
- Scientific contract: one metric and one existing frequency band are analyzed per request; matrices retain ordered cortical channels and existing dimensionless `[0,1]` weight semantics. No database migration or new numerical dependency is planned.
- Compatibility: the existing single-window API shape remains compatible with additive provenance fields; its algorithm version changes because implicit artifact screening is removed and explicit reject-policy intervals are now honored. The new endpoint has explicit validation errors for insufficient clean windows, inconsistent channels, and unsupported state counts.
- Migration: no stored results are rewritten; results use a new algorithm version and are reproducible from source identity plus explicit request parameters.
