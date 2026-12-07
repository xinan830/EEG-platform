# Review Connectivity

## Purpose

Present backend-computed electrode connectivity in the recording review without losing playback updates or implying unsupported spatial/clinical meaning.

## ADDED Requirements

### Requirement: Playback connectivity refresh is latest-wins and non-starving

Each review slot MUST allow at most one connectivity request in flight. While it is pending, playback updates MUST replace one pending target with the newest target without cancelling the in-flight request. On completion, the latest pending target is serviced. A response MUST be discarded if its recording, slot, configuration, or lifecycle identity no longer matches. Repeated requests that clamp to the same actual file window MUST be deduplicated.

#### Scenario: Playback advances during a slow request

- **WHEN** playback advances several times before a connectivity request completes
- **THEN** the current request is allowed to complete
- **AND** only the newest pending target is requested afterward

#### Scenario: Configuration changes while a request is pending

- **WHEN** the slot closes or its recording, montage, preprocessing, metric, band, or window changes
- **THEN** the stale response is not published
- **AND** the next request uses the new configuration

### Requirement: Electrode rendering reports unmapped channels

The connectivity view MUST map eligible electrode nodes using the canonical electrode-position source. It MUST distinguish signals excluded by formula from eligible signals without positions, and MUST NOT silently discard connections due to failed label mapping. The UI MUST state that its display threshold only hides/shows edges and is not a significance test.

#### Scenario: A valid channel lacks a coordinate

- **WHEN** the backend returns an eligible channel with no canonical display position
- **THEN** the view reports the channel as unmapped/spatially unavailable
- **AND** does not assign the edge to another electrode

### Requirement: Delta controls prevent impossible windows

When Delta's five-clean-epoch minimum cannot fit in the selected window or remaining recording duration, the review controls MUST prevent that request and explain the minimum duration. The backend remains authoritative and rejects an invalid request even if called outside the UI.

#### Scenario: Select Delta with too short a window

- **WHEN** the selected duration cannot satisfy Delta's minimum clean-epoch requirement
- **THEN** the control is disabled or the request is blocked with an explicit explanation
