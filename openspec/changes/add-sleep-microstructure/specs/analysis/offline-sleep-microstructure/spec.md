## ADDED Requirements

### Requirement: Detect events using a bound sleep staging result
The system SHALL detect spindle and slow-wave events on the confirmed staging EEG channel and in the scored N2 and N3 intervals. It SHALL use unfiltered calibrated voltage at the original sample rate. Events SHALL include the channel, stage, start, peak, end and duration in recording-relative seconds, and detector-specific measurements with explicit units.

#### Scenario: Staging or source identity changes
- **WHEN** the requested staging digest or the signal identity no longer matches
- **THEN** the system SHALL reject detection and require refreshed staging

#### Scenario: Quality exclusion
- **WHEN** an event overlaps a configured bad interval, or crosses out of its assigned stage
- **THEN** the system SHALL exclude the event
- **AND** each stage's density SHALL be computed per minute of valid exposure with unavailable density when exposure is zero

### Requirement: Inspect events after sleep staging
The sleep staging panel SHALL expose detection on demand and provide views for both event types, including a table and per-stage statistics. Selecting a row SHALL seek the recording waveform to the event peak. Loading, empty and unavailable states SHALL be distinguishable.

#### Scenario: An event is selected
- **WHEN** the user selects a slow wave
- **THEN** playback SHALL seek to its negative peak on the recording timeline
