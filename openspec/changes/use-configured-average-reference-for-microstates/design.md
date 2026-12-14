# Design

## Context

WPF montage selection controls the signal projection consumed by review and scientific preprocessing. Microstates must use that same projection or its results cannot be compared with the waveform and preprocessing views.

## Decisions

- Resolve `effective_montage_id = request.montage_id or recording.selected_montage_id`.
- Use `select_analysis_montage` and `raw_unprojected=False`, so the continuous preprocessing service reads the immutable projected snapshot.
- Treat saved formulas as the authority for the selected montage's reference semantics. A selected `REF`, average, specified-pair, or common channel reference is already applied and must not be rereferenced again.
- Reject mixed or per-channel bipolar formulas because they do not define one common topography reference.
- Preserve the internal CAR path only for recordings without an effective selected montage.
- Include effective montage ID, normalized reference mode/group, source snapshot digest and algorithm version in cache/provenance.

## Compatibility and migration

This is additive for existing recordings. No database migration is needed. Legacy recordings without a selected montage retain the algorithm CAR fallback. Invalid selected snapshots fail explicitly with the existing structured microstates unavailable contract.

## Scientific contract

Inputs remain float64 volts with explicit sample rate and projected channel labels. The selected montage projection is applied before continuous channel/bad-segment resolution, filtering, GFP peak extraction and clustering. The result records the exact montage and reference semantics so it can be reproduced and compared with preprocessing.
