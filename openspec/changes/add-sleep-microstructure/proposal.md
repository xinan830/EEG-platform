## Why

The sleep staging panel needs event-level inspection of spindles and slow waves alongside the existing hypnogram.

## What Changes

- Detect YASA spindles and slow waves on the staging EEG channel after explicit user action.
- Show stage counts, density and events, and seek to an event peak when selected.

## Capabilities

### New Capabilities

- `analysis/offline-sleep-microstructure`: staging-bound event detection, statistics and desktop inspection.

### Modified Capabilities

None.

## Impact

Adds a recording endpoint, an additive staging result identifier and a sleep panel section. Existing recordings and stage results require no migration.
