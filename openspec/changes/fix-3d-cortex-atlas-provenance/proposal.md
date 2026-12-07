# Proposal

## Why

The Allen preview transfers DK and Yeo-7 labels using nearest points after a display fit. Those labels can disagree with the anatomy shown on screen. The generated metadata also describes the previous surface.

## What Changes

- Deliver the Allen surface with its native Allen and lobar labels. Do not expose fsaverage DK/Yeo-7 in this view.
- Disclose Allen source identity, geometry transform and the scope of the scalp convex hull check.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `analysis/eeg-topomap`: Bind 3D atlas rendering and picking to the matching template surface.

## Impact

The desktop consumes the Allen surface through the existing read-only cortex endpoint and presents its native 104-region partition by default. No recording migration, EEG timing, signal units, channel ordering, or scientific analysis changes are required.
