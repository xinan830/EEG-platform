## Why

Researchers need to inspect periodic peaks and the aperiodic 1/f background from the same offline EEG spectrum, with channel-level fits and a spatially honest exponent map.

## What Changes

- Add a typed recording API for bounded FOOOF/specparam decomposition using the shared offline preprocessing source.
- Add a Review panel with per-channel spectrum/model views, exponent topomap and data exports.
- Exclude explicitly labeled auxiliary physiology from cortical fitting and prevent topomap interpolation when spatial or fit-quality evidence is insufficient.

## Capabilities

### New Capabilities

- `analysis/offline-specparam-review`: quality-aware periodic/aperiodic decomposition and desktop inspection.

### Modified Capabilities

None.

## Impact

Adds one recording endpoint and a desktop Review panel. Results are computed on demand and held in a bounded in-process cache; no database migration or EDF changes are required.
