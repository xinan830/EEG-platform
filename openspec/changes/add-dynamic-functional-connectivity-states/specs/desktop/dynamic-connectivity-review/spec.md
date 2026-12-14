# Spec Delta

## Purpose

Lets researchers inspect dynamic EEG connectivity states in Review while keeping the selected recording time, computed network state, quality gaps, and analysis provenance aligned and interpretable.

## ADDED Requirements

### Requirement: Present dynamic connectivity states with their measured time and quality
The Review panel SHALL display the state sequence on the absolute recording-time axis, identify unavailable windows as gaps, and allow inspection of each state's mean connectivity matrix and transition statistics. State IDs SHALL be presented as data-driven labels without fixed anatomical interpretation.

#### Scenario: Navigate a valid state window
- **WHEN** a user selects or follows a valid state window
- **THEN** the panel identifies its state and absolute time and displays the corresponding state matrix and quality details

#### Scenario: A rejected interval interrupts the state sequence
- **WHEN** analysis contains unavailable windows between valid windows
- **THEN** the time ribbon shows a visible gap and does not draw a continuous state or inferred transition across it

#### Scenario: Sliding windows overlap on the absolute time axis
- **WHEN** adjacent windows overlap
- **THEN** drawing and selection share non-overlapping display cells split halfway between window centers, unavailable cells remain gray, and selecting a cell navigates to its original backend window center

#### Scenario: Compare matrix strength between states
- **WHEN** a researcher switches between state-average matrices
- **THEN** a labeled absolute 0–1 color scale is retained so equal values have equal colors across states

### Requirement: Show settings and export the displayed result faithfully
The Review panel SHALL expose the metric, frequency band, analysis interval, window length, step, state count, and stability settings used by the backend. CSV export SHALL preserve absolute times, unavailable-window reasons, state labels, matrix values, summary statistics, and provenance without recalculating scientific values in the desktop client.

#### Scenario: Export a completed result
- **WHEN** a user exports a completed dynamic connectivity analysis
- **THEN** the exported rows preserve backend values, units, channel order, state identity, time coordinates, and quality status

### Requirement: Prevent stale asynchronous analysis from replacing current Review state
The Review panel SHALL cancel or ignore results whose recording, montage, preprocessing snapshot, selected interval, or request revision no longer matches the current user selection.

#### Scenario: Inputs change while analysis is running
- **WHEN** a newer request supersedes an in-flight request
- **THEN** the older response SHALL NOT replace the current state ribbon, matrices, or provenance

#### Scenario: Input changes before a debounced request reaches the server
- **WHEN** a scientific input changes or becomes invalid before request preparation finishes
- **THEN** export of the previous result is immediately disabled, including when the pending refresh is cancelled
