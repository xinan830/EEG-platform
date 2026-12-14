# Proposal

## Why

Microstates, preprocessing, and the WPF waveform must consume the same selected analysis montage. When the display/preprocessing montage is `REF`, silently replacing it with a configured average reference changes the analysis signal and makes the user's channel selection ineffective.

## What Changes

- Bind microstates to `request.montage_id` or the recording's selected montage, exactly as preprocessing does.
- Prepare the selected projected signal (`REF`, average, specified pair, or another validated common reference) and never apply a second CAR.
- Use microstates' internal CAR only for recordings with no selected montage at all.
- Record the effective montage and reference semantics in provenance and cache keys so display, preprocessing, and microstates can be compared directly.
- Reject mixed/bipolar or invalid selected reference formulas with a structured unavailable result instead of silently changing the reference scheme.

## Capabilities

### New Capabilities
- `analysis/microstates-reference-resolution`: Share the selected montage with preprocessing and microstates.

### Modified Capabilities

None.

## Impact

Affects the backend microstates service, recording signal provenance, scientific input preparation and focused microstates tests. No public WPF montage switching API changes and no recording file migration are required. Existing recordings without a selected montage retain the algorithm CAR fallback.
