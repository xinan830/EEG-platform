## ADDED Requirements

### Requirement: Decompose offline EEG spectra
The system SHALL fit periodic peaks and a fixed or knee aperiodic background for a requested recording-time interval using the shared offline preprocessing source. PSD passed to specparam SHALL use µV²/Hz, while source samples SHALL remain in volts. Results SHALL identify the actual interval, sampling rate, fit range, selected channels, algorithm and library versions, and fit-quality metrics.

#### Scenario: Fit band conflicts with preprocessing
- **WHEN** the requested fit range overlaps a preprocessing filter transition or notch guard
- **THEN** the system SHALL reject the request with a stable structured error rather than return a misleading fit

#### Scenario: Bad or insufficient data
- **WHEN** a Welch segment overlaps rejected samples or contains non-finite values
- **THEN** the system SHALL omit that segment and report clean and total segment counts
- **AND** if too few clean segments remain, the system SHALL return an unavailable result with a stable error code

### Requirement: Present only supported cortical exponent maps
The system SHALL exclude explicitly labeled auxiliary physiology from cortical fitting. It SHALL create a scalp exponent topomap only when enough successful, quality-qualified channels have validated coordinates and span the scalp; otherwise it SHALL report why the map is unavailable.

#### Scenario: Ambiguous channel name
- **WHEN** a channel label does not establish whether it is cortical or auxiliary
- **THEN** the system SHALL preserve the source identity and SHALL NOT silently classify it from an ambiguous numeric or short label

#### Scenario: Insufficient spatial support
- **WHEN** fit-quality or electrode-coverage gates are not met
- **THEN** the system SHALL return an unavailable topomap and SHALL NOT extrapolate a whole-scalp map

### Requirement: Inspect decomposition in Review
The desktop Review panel SHALL present per-channel observed, modeled, aperiodic and flattened spectra, fit parameters and peak details. It SHALL expose loading, unavailable and fit-failure states distinctly and export the displayed result data with units and provenance.

#### Scenario: A channel is selected
- **WHEN** the user selects a fitted channel in the Review panel
- **THEN** the panel SHALL show that channel's observed spectrum, full model, aperiodic component, flattened spectrum and fitted peaks

#### Scenario: The fit is unavailable
- **WHEN** the request has insufficient clean data or a channel fit fails
- **THEN** the panel SHALL distinguish the unavailable or failed state from a valid zero-valued result
