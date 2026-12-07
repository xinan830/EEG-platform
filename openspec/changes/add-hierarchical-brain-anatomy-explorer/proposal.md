# Proposal

## Why

The current 3D brain view can show deep anatomy in three combined layers, while the 143 deep structures and 30 hindbrain structures cannot be browsed as a coherent hierarchy. An educational explorer should let users move from a major anatomical group to an individual named structure, inspect its function, and isolate it in the model.

## What Changes

- Add one searchable anatomy directory for all 277 structures, grouped into 104 cortical gyri and six deep-structure/cerebellum/brainstem categories.
- Preserve source structure identity through hindbrain asset generation and include structure metadata in the existing model payload.
- Support selecting, showing, hiding, isolating, and individually exploding supported structures while retaining hemisphere, opacity, and whole-model explode controls.
- Present educational descriptions as reference information and keep atlas/provenance context visible.

## Capabilities

### New Capabilities

- `viewer/hierarchical-brain-anatomy`: Grouped discovery, selection, and visibility control for individual structures in the 3D brain viewer.

### Modified Capabilities

None.

## Impact

- Allen brain asset generation and packaged metadata/NPZ.
- Backend 3D brain payload serialization.
- Bundled Topomap3D anatomy explorer and focused tests.
- No changes to EEG processing, algorithms, public clinical claims, or database/API endpoints beyond the existing viewer payload.
- Existing model assets are regenerated from the configured source GLB. The Allen model identity/hash must change with the asset format.
