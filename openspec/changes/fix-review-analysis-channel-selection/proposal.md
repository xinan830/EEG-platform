# Proposal

## Why

Review analysis channel selectors can silently jump back to the first channel when their available-channel list refreshes. This discards the user's chosen channel and can make a result appear to belong to a different source channel.

## What Changes

- Preserve the selected channel when the available-channel collection is refreshed.
- If a refreshed result does not contain the selected channel, retain the user's choice and report the unavailable result rather than selecting another channel.
- Apply the same selection-state behavior to PAC, entropy, FOOOF/specparam, and PSD Review panels.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `desktop/review-algorithm-link`: specify stable channel selection across option refreshes and explicit unavailability when the selected channel disappears.

## Impact

- WPF Review view models and their selection tests; no backend calculation or public API changes.
- The selected analysis channel and backend request channel remain the same identity. EEG sample units, channel order in backend responses, filter/reference configuration, and scientific formulas are unchanged.
- Existing settings and saved Runs require no migration. The behavior change only affects in-session selector refreshes.
- No clinical or scientific validity claim is introduced; this is a UI state-integrity correction.
