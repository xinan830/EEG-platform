# Algorithm validation baseline

## Purpose

Define engineering validation views and independent checks without turning frontend display code into a second scientific implementation.
## Requirements
### Requirement: Display backend algorithm evidence read-only

Validation dialogs SHALL display algorithm versions, time ranges, reference, filters, sampling frequency, frequency grid, window configuration, quality counts, units, and backend-returned values without recomputing EEG metrics in the frontend.

#### Scenario: Inspect a spectral result

- **WHEN** the user opens algorithm validation for F3
- **THEN** the dialog shows the executed backend contract and channel values associated with that result

### Requirement: Support single-window PSD inspection

Static spectral validation SHALL allow a 4-second absolute window and display all 117 backend PSD points from 1.00 through 30.00 Hz at 0.25 Hz spacing.

#### Scenario: Inspect 10-14 seconds

- **WHEN** the user selects a static single window starting at `10.000 s`
- **THEN** the dialog shows the `10.000-14.000 s` range, 117 frequencies, and 117 linear PSD values in `uV^2/Hz`

### Requirement: Compare a spectrogram row to static PSD

The validation view SHALL request the static 4-second PSD corresponding to a selected spectrogram center and report maximum absolute error, maximum relative error, and pointwise pass/fail. Error summarization MAY occur in the frontend; source spectra SHALL come from the backend.

#### Scenario: Compare center 12 seconds

- **WHEN** center `12.000 s` is selected
- **THEN** spectrogram row `12.000 s` is compared with static PSD for `10.000-14.000 s` on the same channel and contract

### Requirement: Distinguish engineering and clinical validation

The system SHALL label current automated checks as engineering validation and SHALL NOT infer diagnostic or clinical validity from a passing result.

#### Scenario: Produce PASS

- **WHEN** two implementations agree within the declared floating-point tolerance
- **THEN** the report states engineering parity only and does not produce a clinical conclusion

### Requirement: Run independent PSD reference validation from the workbench

The frontend SHALL display backend-returned contract details and SHALL NOT
recompute spectral values. It SHALL allow a user to start an independent PSD
reference check for the active analysis range and current channel order, then
render only the returned engineering validation result.

#### Scenario: Run an independent PSD check from the workbench
- **WHEN** the user starts an independent PSD check with a valid active range
- **THEN** the browser SHALL submit the range and channel order to the backend
- **AND THEN** display PASS/failure, point count, maximum errors and the
  backend-defined engineering-only scope without calculating PSD locally.

### Requirement: Validate combined execution and directional reuse separately

The platform SHALL mark a combined strategy or reuse direction validated only
when algorithm-scoped replayable engineering evidence exercises that path.
Combined validation SHALL compare overlapping preview/background execution to
uncached execution with the same source, active scientific identity, channel
order, preprocessing, units and actual sample bounds.

#### Scenario: Compare execution evidence
- **WHEN** validation checks combined work and directional reuse
- **THEN** It SHALL compare arrays, quality, intermediate evidence and provenance with explicit tolerances and report failed coordinates.
- **AND** A frozen lifecycle summary alone SHALL NOT establish combined parity.
- **AND** Unsupported reuse directions SHALL remain explicit.

#### Scenario: Validate overlapping preview and background execution

- **WHEN** an official algorithm is validated for combined execution
- **THEN** evidence demonstrates overlapping preview and background lifecycles, independent cancellation and matching numerical results for the same scientific windows
- **AND** unavailable results retain their structured reason and null numerical value

#### Scenario: Validate on-demand result reuse by full analysis

- **WHEN** a full analysis consumes a previously computed on-demand window
- **THEN** evidence confirms actual reuse and compares the result with a full analysis computed without that cached window
- **AND** incompatible identity or invalid evidence triggers recomputation rather than reuse

#### Scenario: Declare a new algorithm without evidence

- **WHEN** a newly registered algorithm has no algorithm-scoped combined evidence
- **THEN** its combined validation status remains unvalidated regardless of other algorithms passing shared lifecycle tests
