# Proposal

## Why

The new offline connectivity view can treat bipolar derivations as electrode nodes, report a requested interval as fully analyzed when trailing samples were unused, and continually cancel playback requests before they finish. These defects make the displayed graph and its timing unreliable.

## What Changes

- Admit only formula-verified single-electrode signals (including valid average-referenced signals) to electrode-level connectivity, and expose excluded/unmapped channels explicitly.
- Keep one connectivity request in flight during playback and retain only the newest pending window, with lifecycle/configuration checks before publishing.
- Report the interval covered by complete analysis epochs and reject windows that cannot meet the selected band's minimum clean-epoch requirement.
- Pin the metric, frequency-edge, epoch, and quality semantics with independent numerical tests.

## Capabilities

### New Capabilities

- `analysis/eeg-connectivity`: Electrode-level connectivity calculation and trustworthy window coverage.
- `desktop/review-connectivity`: Playback-safe connectivity presentation and explicit spatial eligibility.

### Modified Capabilities

None.

## Impact

Changes are limited to the existing FastAPI connectivity service/primitives, WPF review refresh and 3D electrode projection, focused tests, and OpenSpec documentation. The endpoint schema and algorithms remain unchanged; invalid windows may now return a stable structured unavailability error instead of a misleading partial result. No database migration or clinical-validity claim is introduced.
