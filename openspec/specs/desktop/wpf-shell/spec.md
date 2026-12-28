# desktop/wpf-shell Specification

## Purpose
Organize project navigation and workspace ownership in the WPF application.

## Requirements
### Requirement: Desktop shell reports local scientific-engine connectivity

The desktop shell SHALL query the configured local backend health endpoint using a bounded timeout and display backend availability separately from acquisition state.

#### Scenario: Local backend responds successfully

- **WHEN** the backend responds to `GET /api/health` with `status: ok`
- **THEN** the desktop shell SHALL show the scientific engine as available
- **AND** it SHALL not infer that an EEG device is connected

#### Scenario: Local backend is unavailable

- **WHEN** the health request times out, fails to connect, or returns an invalid response
- **THEN** the desktop shell SHALL show the scientific engine as unavailable with a readable diagnostic
- **AND** the desktop process SHALL remain usable

### Requirement: Desktop shell does not fabricate live acquisition

The desktop shell SHALL expose device and acquisition state explicitly. It
SHALL start with no configured live stream and provide an amplifier-settings
surface where a user can choose an explicit local SDK DLL and test the
connection. It SHALL only display devices, rates, and ranges returned by the
SDK, and SHALL require explicit device/rate/reference-range/bipolar-range
selection before recording.

#### Scenario: Handle absent acquisition data
- **WHEN** the desktop has no live device data
- **THEN** It SHALL not display generated channels, sample rates, EEG samples, impedance values, or analysis results.

#### Scenario: No acquisition adapter is installed

- **WHEN** the desktop shell starts without applied ANT/eego configuration
- **THEN** it SHALL show device state as not configured
- **AND** it SHALL not display generated channels, sample rates, EEG samples,
  impedance values, or analysis results.

#### Scenario: Configuration has not been applied

- **WHEN** the desktop shell starts or no SDK DLL has been selected
- **THEN** testing a connection and recording SHALL not create a device or stream
- **AND** the shell SHALL explain that amplifier configuration is required.

#### Scenario: Device scan succeeds

- **WHEN** the configured ANT adapter returns one or more devices
- **THEN** the shell SHALL display only the returned device identities,
  sampling rates, and reference/bipolar range choices
- **AND** it SHALL require a selected device, rate, and both ranges before recording.

#### Scenario: Recording starts and stops

- **WHEN** the selected device stream opens successfully
- **THEN** the shell SHALL show the actual stream metadata and coordinator
  state
- **AND** stopping or closing the desktop shell SHALL complete or abort local
  raw recording and release the stream.

### Requirement: Desktop shell preserves scientific ownership boundaries

The desktop shell SHALL use the existing backend API only for its initial connectivity check and SHALL NOT write the backend SQLite database, create scientific artifacts, or recompute EEG algorithms.

#### Scenario: User refreshes connection state

- **WHEN** the user refreshes local connection state
- **THEN** the desktop shell SHALL only request backend health information
- **AND** it SHALL not create an AnalysisRun or modify scientific data

### Requirement: Open the project list as the desktop landing view

The desktop shell SHALL present the project list when the application first opens, with the project status filter initially set to “进行中”. The user SHALL retain access to the other project status filters and other workspace views.

#### Scenario: Application starts

- **WHEN** the desktop shell finishes initializing
- **THEN** it SHALL show the project list and select the project-list navigation item
- **AND** the project list SHALL initially filter to projects with status “进行中”

#### Scenario: User changes the project status filter

- **WHEN** the user selects another available status filter
- **THEN** the project list SHALL apply that filter and display the selected filter state

### Requirement: Apply a restrained blue brand palette

The desktop shell and project-management views SHALL use a consistent blue-led brand palette with no more than three brand accent colors. White and neutral grays MAY be used as surfaces and text colors. Semantic status indicators and EEG channel traces MAY use distinct data colors when needed for meaning and legibility; they SHALL NOT be used as additional brand accents.

#### Scenario: Display primary shell actions

- **WHEN** the shell displays navigation, primary actions, or selected states
- **THEN** those elements SHALL use the shared blue brand palette consistently
- **AND** green SHALL NOT be used as a primary brand accent

#### Scenario: Display status indicators or EEG traces

- **WHEN** status indicators or multi-channel EEG traces are displayed
- **THEN** their colors SHALL preserve semantic distinction and contrast
- **AND** those data colors SHALL remain distinct from the shell's brand palette role.

### Requirement: Use shared slim scrollbars throughout the desktop
Desktop controls using application scrollbar resources SHALL use a shared slim style, occupying 6 DIP across the track with a 4 DIP rounded thumb in either orientation. Hovering or dragging SHALL darken the thumb. The style SHALL preserve scrolling, track paging and thumb dragging without changing scientific data or time-navigation controls.

#### Scenario: Scroll vertically or horizontally
- **WHEN** a table, list or scrollable panel has content overflowing its viewport
- **THEN** its visible vertical scrollbar occupies 6 DIP in width and its horizontal scrollbar occupies 6 DIP in height while spanning the available scrolling axis
- **AND** paging and dragging update the corresponding offset in the expected direction

#### Scenario: Use a previously styled list
- **WHEN** a page explicitly uses the existing SlimTableScrollBarStyle resource
- **THEN** it receives the same slim presentation without losing its scrolling behavior
