# desktop/wpf-official-algorithms Specification

## Purpose
Connect desktop analysis controls and displays to official algorithm contracts.

## Requirements
### Requirement: Register a completed WPF recording before analysis

The desktop SHALL register a completed local recording through the backend
registration contract before creating an official Analysis Run. Registration
SHALL carry the immutable manifest identity, sampling rate, actual channel
order and units, recording start UTC, sample-counter segments, and explicit
gaps.

#### Scenario: Valid completed recording is registered

- **WHEN** WPF submits a complete manifest whose referenced chunks exist and
  decode as sample-major float64 V data
- **THEN** the backend returns a stable `recording_id`
- **AND** repeated registration of the same source identity returns the same
  recording identity
- **AND** no scientific Run or artifact is created by registration alone

#### Scenario: Incomplete recording is rejected

- **WHEN** a manifest is missing, incomplete, corrupt, or contains an
  ambiguous channel/unit declaration
- **THEN** registration fails with a structured error code
- **AND** no Run is created
- **AND** raw files remain unchanged

### Requirement: WPF consumes the authoritative official catalog

The WPF algorithm workspace SHALL load algorithm identity, scientific version,
availability, supported modes, output schema, dynamic policy, and parameter
schema from `GET /api/algorithms`. It SHALL not duplicate scientific parameter
rules or infer channel roles from display names or channel positions.

#### Scenario: Catalog item is unavailable

- **WHEN** the backend marks an official item unavailable or non-runnable
- **THEN** WPF shows the reason and prevents Run submission

### Requirement: WPF submits a traceable offline Run

The WPF algorithm-detail workspace SHALL submit an official Run only for a successfully
registered Recording and SHALL include the selected algorithm ID, exact scientific version,
explicit source channel roles, its selected historical analysis montage identity, exact
analysis output channels and order, requested range, mode, and validated parameter values.

#### Scenario: Trace review input selection
- **WHEN** a recording panel builds an analysis request
- **THEN** Every recording-review algorithm panel SHALL build requests from one captured revision of its workspace's shared montage selection; panels SHALL NOT maintain separate montage selections.
- **AND** In both workspaces, montage identity and output mapping SHALL be part of scientific request identity and SHALL NOT be inferred from waveform output.
- **AND** Explicit current compatible profiles SHALL be validated and persisted as immutable snapshots before selection; provenance SHALL distinguish acquisition from analysis snapshots.

#### Scenario: Submit a Run using the current review-workspace selection

- **WHEN** a review algorithm has valid required roles and a valid requested range
- **THEN** the request contains the one active workspace montage snapshot and its resolved ordered outputs
- **AND** WPF performs no scientific calculation locally

#### Scenario: Static Run is submitted

- **WHEN** a client selects a runnable official algorithm, a valid historical montage,
  valid analysis outputs, and a valid range
- **THEN** WPF creates one Run containing the selected montage and output mapping
- **AND** WPF does not calculate any scientific value locally

#### Scenario: Montage changes before submission

- **WHEN** the user changes the historical montage from REF to AV before submitting
- **THEN** the request contains AV and the corresponding output channel names
- **AND** the request does not contain the prior REF output as the active analysis input

#### Scenario: The review selection changes while a request is prepared

- **WHEN** the workspace montage revision changes before request submission is committed
- **THEN** WPF discards or rebuilds the request from one latest selection snapshot
- **AND** it does not submit montage identity and channel mappings captured from different revisions

#### Scenario: Montage mapping is unavailable

- **WHEN** the requested montage cannot resolve one of the recorded source channels
- **THEN** WPF refuses submission with a structured mapping error
- **AND** no Run is created

#### Scenario: A selected review montage cannot resolve a required role

- **WHEN** the shared review selection cannot provide one or more required algorithm roles
- **THEN** WPF refuses submission with a structured mapping error
- **AND** it creates no Run and does not substitute a prior montage or positional channel

### Requirement: Standalone algorithm requests use one captured montage snapshot

The standalone algorithm workspace SHALL submit official Runs and preview requests using one captured `WorkspaceMontageSelectionSnapshot`, including montage ID, revision, fingerprint, and resolved ordered output mappings. It SHALL not combine a montage value from one state owner with channels from another.

#### Scenario: Submit a Run after changing montage

- **WHEN** the user changes the algorithm workspace montage before submission
- **THEN** the request contains the current montage snapshot and its resolved outputs
- **AND** no previous montage output remains an active input

#### Scenario: Selection changes while a request is prepared

- **WHEN** the selection revision changes before request submission completes
- **THEN** the request is discarded or rebuilt from one current snapshot
- **AND** a mixed-revision request is never submitted

### Requirement: WPF tracks Run and result provenance

WPF SHALL poll Run status until a terminal state and SHALL display terminal
errors using structured codes. A completed result SHALL show algorithm identity,
scientific version, requested/actual ranges, channel order, units, quality
state, and backend-returned values or matrices.

#### Scenario: Quality-gated result is returned

- **WHEN** the backend returns `gate_failed`, `Rejected`, or `Unavailable`
- **THEN** WPF displays the state and reason
- **AND** it does not display a fabricated numeric zero

### Requirement: Structured result preview remains backend-owned

WPF SHALL obtain PSD/STFT structured values and axes through the bounded
structured-preview endpoint. Null cells SHALL remain unavailable; WPF SHALL
not perform FFT, dB conversion, interpolation, integration, or quality
classification.

#### Scenario: WPF renders a structured preview

- **WHEN** a completed PSD or STFT Run has a valid structured preview
- **THEN** WPF renders the returned axes, units, values, and window states
- **AND** a returned null cell is shown as unavailable rather than zero
- **AND** no scientific transformation is performed in the desktop process

### Requirement: Real-time algorithms remain out of scope

This specification SHALL NOT define a streaming algorithm Runtime or imply
that an offline Analysis Run is a real-time result. A future streaming change
MUST define its own back-pressure, discontinuity, latency, and sequence
contracts.

#### Scenario: Live acquisition is not submitted as an offline Run

- **WHEN** a recording is still acquiring, paused, or has not passed completed
  manifest validation
- **THEN** WPF does not submit it as an official offline Analysis Run
- **AND** the acquisition and raw-writing state machines continue independently

### Requirement: The static PSD form uses explicit project recording and analysis inputs

WPF SHALL select a completed recording from the project catalog and register it
before enabling a static PSD Run. The operator SHALL explicitly choose one
backend-declared EEG channel and requested start/end range. WPF SHALL reject
empty, non-finite, reversed, or out-of-recording ranges before submission.

#### Scenario: The operator submits static PSD

- **WHEN** a completed project recording is registered and the operator chooses PSD, an available channel, and a valid requested range
- **THEN** WPF submits those exact inputs and the selected scientific version to the backend
- **AND** no other official algorithm is submitted using the PSD-only form

### Requirement: The PSD result is a rendering of backend output

The WPF PSD result view SHALL display the backend-returned frequency axis,
power-density unit, and available values. Null or non-finite preview cells
SHALL remain unavailable and SHALL NOT be replaced by zero.

#### Scenario: A completed PSD Run has a structured preview

- **WHEN** the backend returns a bounded static frequency series
- **THEN** WPF draws only the returned points with explicit axis labels and units
- **AND** requested and actual ranges and Run identity remain visible

### Requirement: Configure declared dynamic modes

The WPF algorithm workflow SHALL expose dynamic mode only for catalog entries
that declare `dynamic`, and SHALL populate window and step choices from the
selected algorithm's `dynamic_policy`.

#### Scenario: Dynamic policy is declared

- **WHEN** a runnable algorithm advertises dynamic mode
- **THEN** the client shows dynamic mode and the backend-provided window and
  step defaults/options.

#### Scenario: Dynamic mode is unavailable

- **WHEN** an algorithm does not advertise dynamic mode
- **THEN** the client keeps the static workflow and does not submit a dynamic
  configuration.

### Requirement: Submit dynamic runs without client science

The WPF client SHALL submit `mode`, `dynamic_window_s`, and `refresh_step_s`
to the existing official algorithm Run endpoint and SHALL NOT calculate EEG
metrics locally.

#### Scenario: Submit a dynamic run

- **WHEN** the user selects dynamic mode and submits a valid range
- **THEN** the client sends the selected channel, range, mode, window, and step
  to the existing official algorithm endpoint.

### Requirement: Render dynamic result provenance

The client SHALL display backend-returned time points or structured window
states, units, and quality summaries. `Partial`, `Complete`, `Rejected`, and
`Unavailable` SHALL remain distinguishable, and null values SHALL NOT be shown
as zero.

#### Scenario: Display dynamic states

- **WHEN** a completed dynamic Run contains multiple window states
- **THEN** the client displays the backend window count, state counts, and unit
  without changing the returned values.

### Requirement: Preserve TNK on-demand chart history for the active session

The TNK desktop workspaces SHALL retain every accepted on-demand result window
from the active session for chart projection until that session is reset or
closed. History retention SHALL NOT use a fixed window-count limit. Duplicate
windows SHALL be replaced by identity, late recovered windows SHALL update
their actual time positions, and unavailable windows and delivery gaps SHALL
remain explicit.

#### Scenario: Filter visible history
- **WHEN** an active TNK chart uses the panel-open time
- **THEN** A panel-open time filter MAY hide earlier points from Review presentation, but SHALL NOT discard accepted history needed by the active session.

#### Scenario: Playback continues beyond the former history limit

- **WHEN** the active TNK session accepts more than 600 result windows
- **THEN** the earliest accepted window remains available in the session chart
- **AND** the newest window is added without removing earlier accepted windows
- **AND** the visible Review series still begins at its captured panel-open time.

### Requirement: Keep the Review TNK chart bounded by published results

The Review TNK chart SHALL use the shared Review playback coordinator only for
selection and lag reporting. It SHALL not render a second playback cursor or
expand its visible time range into a future interval with no accepted result;
the chart right edge SHALL remain at the latest accepted result window.

#### Scenario: Playback is ahead of published analysis

- **WHEN** the Review playback position is later than the latest accepted TNK result
- **THEN** the waveform shows the shared playback cursor
- **AND** the TNK chart contains no algorithm-owned cursor or blank future region.

### Requirement: Preserve static workflows

Adding dynamic controls SHALL NOT change static request payloads or existing
static result rendering.

#### Scenario: Run an existing static algorithm

- **WHEN** the user keeps static mode selected
- **THEN** the client sends the existing static payload and renders the existing
  scalar or structured result path.

### Requirement: Preserve dynamic RBP bands

Dynamic RBP SHALL return Delta, Theta, Alpha, and Beta relative-power values
for every planned window. The client SHALL display those backend values without
reducing them to one scalar or recomputing them.

#### Scenario: Dynamic RBP window

- **WHEN** a dynamic RBP Run completes for a valid window
- **THEN** the result contains all four band values and the window state.

### Requirement: WPF submits static Band Ratio with two explicit frequency bands

WPF SHALL allow Band Ratio in static mode and SHALL submit one registered
channel, exact time range, numerator and denominator band edges, algorithm ID,
and scientific version. It SHALL reject invalid ordering and Nyquist bounds
before submission.

#### Scenario: Valid Band Ratio request

- **WHEN** the operator selects Band Ratio, a channel, a valid time range, and
  two valid bands below Nyquist
- **THEN** WPF submits those exact inputs to one official Run

#### Scenario: Invalid Band Ratio bands

- **WHEN** either band is missing, nonfinite, negative, reversed, equal, or has
  an upper edge at or above Nyquist
- **THEN** WPF refuses submission with a specific validation message

### Requirement: Band Ratio displays backend-owned scalar output

WPF SHALL display the backend-returned ratio, unit, quality, channel,
requested/actual range, Run identity, and provenance. It SHALL not calculate
the ratio in the client or request a matrix preview.

#### Scenario: Completed Band Ratio result

- **WHEN** the official Run completes with a scalar ratio output
- **THEN** WPF displays the backend value and provenance without client-side
  recomputation

### Requirement: WPF submits static FAA with two distinct source channels

WPF SHALL allow FAA only in static mode and SHALL submit the registered F3
source channel, registered F4 source channel, exact time range, algorithm ID,
and scientific version. It SHALL reject missing, unknown, or identical source
channels before submission.

#### Scenario: Valid FAA request

- **WHEN** the operator selects FAA, two different registered channels, and a
  valid static time range
- **THEN** WPF submits both source channels to one official FAA Run

#### Scenario: Invalid FAA channel selection

- **WHEN** either channel is missing/unknown or both selectors contain the same
  channel
- **THEN** WPF refuses submission with a specific validation message

### Requirement: FAA displays backend-owned scalar output

WPF SHALL display the backend-returned FAA value, unit, quality, source
channels, requested/actual range, Run identity, and provenance. It SHALL not
recompute Alpha power or FAA in the client.

#### Scenario: Completed FAA result

- **WHEN** the official FAA Run completes with a scalar result
- **THEN** WPF displays the backend value and provenance without client-side
  recomputation

### Requirement: WPF submits static IAPF using a registered channel

WPF SHALL allow static IAPF and submit a registered fallback target, exact time range, algorithm ID and scientific version. The backend SHALL resolve the actual posterior ROI; WPF SHALL hide the single-channel selector and display returned actual sources. Missing or unregistered targets SHALL be rejected.

#### Scenario: Valid IAPF request

- **WHEN** the operator selects IAPF and a valid static time range with a registered fallback target
- **THEN** WPF submits those inputs to one official IAPF Run and displays its backend-resolved ROI

### Requirement: IAPF displays backend-owned scalar output

WPF SHALL display the backend-returned IAPF value in Hz, quality, channel,
requested/actual range, Run identity, and provenance. It SHALL not calculate or
interpolate IAPF in the client.

#### Scenario: Completed IAPF result

- **WHEN** the official IAPF Run completes with a scalar result or structured
  unavailable reason
- **THEN** WPF displays the backend value or unavailable state without
  converting null to zero

### Requirement: WPF submits static Peak Frequency with an explicit frequency band

WPF SHALL allow Peak Frequency only in static mode and SHALL submit one
registered backend channel, exact time range, `low_hz`, `high_hz`, algorithm ID,
and scientific version. It SHALL reject invalid band values before submission.

#### Scenario: Valid Peak Frequency request

- **WHEN** the operator selects Peak Frequency, a channel, a valid time range,
  and `low_hz < high_hz < Nyquist`
- **THEN** WPF submits those exact inputs to one official Run

#### Scenario: Invalid frequency band

- **WHEN** either edge is missing/nonfinite/negative, the edges are reversed or
  equal, or the high edge is at or above Nyquist
- **THEN** WPF refuses submission with a specific validation message

### Requirement: Peak Frequency displays backend-owned scalar output

WPF SHALL display the backend-returned peak frequency in Hz, quality, channel,
requested/actual range, Run identity, and provenance. It SHALL not calculate,
interpolate, or request a matrix preview for this scalar result.

#### Scenario: Completed Peak Frequency result

- **WHEN** the official Run completes with a scalar `peak_frequency_hz` output
- **THEN** WPF displays the backend value and its Hz unit together with the
  returned quality, channel, requested/actual range, Run identity, and
  provenance, without requesting a structured matrix preview

### Requirement: WPF submits static RBP using backend-declared inputs

WPF SHALL allow a runnable catalog RBP item in static mode only after a completed
recording is registered. It SHALL submit the selected backend channel, exact
finite in-record start/end seconds, algorithm ID, scientific version, and
`mode=static`. It SHALL not submit dynamic RBP through this form.

#### Scenario: Valid RBP Run

- **WHEN** the operator selects RBP, a registered channel, and a valid range
- **THEN** WPF creates one official Run with those exact inputs
- **AND** WPF retains the Run identity and backend provenance

### Requirement: RBP is displayed as backend-owned band shares

WPF SHALL display backend-returned Delta, Theta, Alpha, and Beta ratio values and
the `ratio` unit. Null values, failed quality, and unavailable results SHALL
remain explicitly unavailable. WPF SHALL not request a matrix preview or
recompute band power.

#### Scenario: Completed RBP result

- **WHEN** the backend returns a completed RBP metric with four band values
- **THEN** WPF displays all four values and the quality/provenance text
- **AND** no PSD curve or STFT bitmap is shown as the RBP result

### Requirement: WPF submits official static STFT with explicit raw inputs

WPF SHALL use a completed, backend-registered recording, one backend-declared raw EEG channel, an explicit finite in-record range of at least four seconds, and the catalog scientific version. It SHALL submit `mode=static` without changing the backend algorithm or raw recording. The dynamic mode SHALL remain unavailable in this form.

#### Scenario: Valid static STFT request

- **WHEN** the operator chooses STFT, a registered channel, and a valid requested start/end range
- **THEN** WPF sends those exact seconds and channel in an official-algorithm Run
- **AND** displays the backend Run identity, requested/actual range, quality, and result status

#### Scenario: Invalid range or channel

- **WHEN** the range is shorter than four seconds, nonfinite, outside the recording, or the channel is absent from the registration response
- **THEN** WPF refuses submission and shows a specific error

### Requirement: STFT preview preserves backend axes, units, quality, and missing cells

WPF SHALL render only a bounded backend-produced static `time x frequency` matrix. Time centers SHALL be labeled in seconds, frequency in Hz, and power in `dB re 1 uV^2/Hz`. WPF SHALL NOT derive spectral power or replace null/nonfinite cells with zero. Invalid shape/unit or a preview over the cell limit SHALL be reported as unavailable without claiming that the completed Run failed.

#### Scenario: A partial preview contains unavailable cells

- **WHEN** a completed Run returns a valid two-dimensional `power_db` matrix containing null cells
- **THEN** WPF leaves those cells visually distinct from numeric power and keeps the backend quality/provenance readable

#### Scenario: Preview exceeds the transport ceiling

- **WHEN** the backend rejects a requested 100,000-cell preview
- **THEN** WPF explains that the saved result is too large for this view and suggests a shorter analysis range

### Requirement: WPF submits static Theta/Beta using a registered channel

WPF SHALL allow Theta/Beta in static mode and SHALL submit one registered
channel, exact time range, algorithm ID, and scientific version.

#### Scenario: Valid Theta/Beta request

- **WHEN** the operator selects Theta/Beta, a registered channel, and a valid
  static time range
- **THEN** WPF submits those exact inputs to one official Run

### Requirement: WPF selects and submits the Theta/Beta frequency mode
WPF SHALL expose Standard and IAF-relative frequency modes for Official Theta/Beta, default to Standard, and submit the selected mode in the scientific Run configuration. WPF SHALL display the backend-returned mode, effective bands, and IAF when used; it SHALL NOT calculate IAPF, band powers, or the ratio.

#### Scenario: Submit standard mode
- **WHEN** the operator selects Standard Theta/Beta and submits an Official Run
- **THEN** the request contains `frequency_mode=standard`
- **AND** the result displays the backend-returned 4–8 Hz and 13–30 Hz bands

#### Scenario: Submit individualized mode
- **WHEN** the operator selects IAF-relative Theta/Beta and submits an Official Run
- **THEN** the request contains `frequency_mode=individualized`
- **AND** the result displays the backend-returned IAF and effective frequency bands

### Requirement: Theta/Beta displays backend-owned scalar output

WPF SHALL display the backend-returned ratio, quality, channel,
requested/actual range, Run identity, and provenance. It SHALL preserve a
backend unavailable result and SHALL not calculate IAPF or the ratio in the
client.

#### Scenario: Completed or unavailable Theta/Beta result

- **WHEN** the official Run completes with a scalar ratio or structured quality
  failure
- **THEN** WPF displays the backend value or unavailable state without
  converting null to zero

### Requirement: WPF provides standard frequency-band presets without hiding exact values

WPF SHALL provide standard band presets for Peak Frequency and Band Ratio,
populate the existing numeric inputs when selected, and submit the resulting
numeric values. Editing a populated value SHALL mark the selection as Custom.

#### Scenario: Preset selection and manual override

- **WHEN** the operator selects Alpha for Peak Frequency or Theta/Beta for Band
  Ratio
- **THEN** WPF fills the corresponding numeric fields, and after any manual
  edit displays Custom while preserving the edited values for validation and
  submission

### Requirement: Fixed official definitions remain distinct from generic presets

WPF SHALL NOT expose frequency preset editing as a replacement for the fixed
IAPF or official Theta/Beta definitions.

#### Scenario: IAPF remains fixed

- **WHEN** the operator selects IAPF
- **THEN** no generic band preset is shown and the backend IAPF contract remains
  unchanged

### Requirement: PSD band-share chart is an independent view component
The WPF PSD detail page MUST render band shares through a standalone chart
component and MUST consume the backend `band_share` array without calculating
PSD, band power, or normalization in the client.
The page MUST offer a chart selector that shows either the PSD spectrum or the
band-share chart in the same main plot area. Changing the chart MUST NOT rerun
the algorithm or reset the selected dynamic time position.

#### Scenario: Show the latest complete dynamic band-share row
- **WHEN** a dynamic PSD timeline reaches a complete window
- **THEN** the chart shows that window's five backend-returned shares
- **AND** changing the timeline updates the chart without changing the PSD
  spectrum component.

#### Scenario: Switch the PSD chart
- **WHEN** the user selects band share or power spectral density
- **THEN** the corresponding SciChart view is shown in the same plot area
- **AND** the selected channel, Run, and dynamic time position are unchanged.

### Requirement: WPF IAPF detail presents backend-owned result and method
The IAPF detail page SHALL display the backend IAPF value in Hz, Peak/COG source and fit diagnostics. It SHALL show unavailable results without substituting zero or a prior value. It SHALL render only backend-provided observed and fitted spectra with declared units. It SHALL NOT fit, flatten, interpolate or select peaks locally. Missing fit curves SHALL remain absent even when observed PSD is available.

#### Scenario: Static result and unavailable result
- **WHEN** an IAPF Run completes with a finite scalar and method evidence
- **THEN** WPF displays that value, unit, source method, channel and Run context
- **WHEN** the result is unavailable
- **THEN** WPF shows the backend failure state without a numeric value
- **AND** any available observed or rejected fitted curves are labeled with that same failure state

### Requirement: WPF IAPF dynamic trend follows recording time
Dynamic IAPF detail and review SHALL inspect the saved completed window reached by the recording-time cursor, without a trend tab. Live acquisition SHALL retain a separate trend of valid adopted values. Rejected windows SHALL retain reasons and SHALL NOT carry preceding adopted values forward.

#### Scenario: Seek across valid and rejected windows
- **WHEN** the operator seeks through dynamic IAPF windows
- **THEN** the fit inspection selects only windows completed at or before the cursor
- **AND** a rejected current window displays no carried-forward IAPF value

### Requirement: IAPF retains the shared quality status card
The IAPF detail page SHALL display the same shared quality status card used by other official spectral algorithms. Its status and failure details SHALL come from the backend IAPF result; dynamic window counts and reasons SHALL reflect windows reached by the current timeline cursor.

#### Scenario: Inspect a rejected IAPF window
- **WHEN** the timeline reaches a rejected IAPF window
- **THEN** the shared card shows its quality state, rejected count and failure reason
- **AND** the operator can expand the window failure details

### Requirement: WPF Peak Frequency detail displays backend-owned values
The Peak Frequency detail SHALL show the backend value in Hz, source channel, actual analysis window and available peak-power evidence. The client SHALL NOT select a peak from PSD data or replace an unavailable result with zero or a prior result.

#### Scenario: Static and unavailable results
- **WHEN** a static Peak Frequency Run provides a finite result
- **THEN** the detail shows that frequency and its declared unit
- **WHEN** the backend result is unavailable
- **THEN** the detail shows its failure reason with no numeric substitute

### Requirement: Dynamic Peak Frequency follows the shared recording-time cursor
The detail trend SHALL reveal only backend-returned complete points at or before the cursor. Rejected or unavailable windows SHALL leave gaps, retain their backend reasons and update shared quality counts only after the cursor reaches them.

#### Scenario: Seek across a rejected window
- **WHEN** the operator seeks from a complete point into a rejected window
- **THEN** the current frequency becomes unavailable and the trend does not carry the previous value forward
- **AND** the shared quality card exposes the rejected window and its reason

### Requirement: Dynamic scalar points preserve structured failures
The backend SHALL serialize each dynamic scalar window's failure object when present, including its code and message, alongside quality status. Successful points SHALL carry no failure.

#### Scenario: Quality gate rejects a dynamic point
- **WHEN** a dynamic algorithm returns a failed window
- **THEN** the Run result series contains that window's structured failure without fabricating a numeric value

### Requirement: Render official RBP in its own WPF detail view

The desktop SHALL display current official RBP (`official-rbp-v2`) as five backend-returned Delta, Theta, Alpha, Beta and Gamma shares over 1–50 Hz in its RBP-owned view. It SHALL NOT compute band integrals, normalize values or replace missing shares with zero. Historical four-band Runs SHALL retain their four-band 1–30 Hz labeling.

#### Scenario: Current five-band static result

- **WHEN** the backend returns a completed current-version static RBP Run
- **THEN** WPF displays five band values and their declared ranges with shared quality and provenance surfaces

#### Scenario: Static RBP result

- **WHEN** a completed current static RBP Run contains five clean band values
- **THEN** WPF displays those values in the declared band order
- **AND** the shared quality and provenance controls remain available

#### Scenario: Static quality failure

- **WHEN** RBP returns a completed Run whose quality gate rejects the result
- **THEN** no numeric share is plotted
- **AND** WPF shows the backend failure reason

### Requirement: Synchronize dynamic RBP with the WPF time cursor

The desktop SHALL display all five current-version backend RBP shares for the selected dynamic window and five trend series. Rejected and unavailable windows SHALL remain gaps.

#### Scenario: Rejected dynamic window

- **WHEN** the cursor reaches a rejected or unavailable current-version RBP window
- **THEN** five current-window shares are unavailable and the trends contain a gap without borrowing a previous value

#### Scenario: Cursor before first window

- **WHEN** the cursor is earlier than the first released RBP window
- **THEN** the result view shows no current-window measurement

### Requirement: WPF renders an official STFT time-frequency result
The WPF STFT detail view MUST render the backend-provided single-channel
`power_db` matrix with declared time, frequency, and dB units. It MUST preserve
unavailable cells and MUST NOT calculate STFT or quality decisions locally.

#### Scenario: Static STFT result
- **WHEN** a static STFT Run returns a valid structured preview
- **THEN** the detail view displays its time-frequency image and axes
- **AND** its displayed time coordinates follow the backend time axis

#### Scenario: Dynamic STFT timeline
- **WHEN** the timeline reaches a complete dynamic window
- **THEN** the detail view displays that window's returned time-frequency matrix
- **AND** the X coordinates use the window start plus backend inner-time centers
- **AND** seeking to another window updates the image without another Run

#### Scenario: Rejected or unavailable window
- **WHEN** the selected dynamic window is rejected or unavailable
- **THEN** no earlier window's heatmap is presented as its result
- **AND** the unavailable state and backend window reason remain visible

### Requirement: Load bounded long-recording PSD previews

The WPF PSD detail loader SHALL request the existing structured preview API
with a 1,000,000-cell budget. Successful previews SHALL preserve backend
spectrum values, band shares and dynamic windows without recomputation.

#### Scenario: Preview exceeds the old desktop budget

- **WHEN** a completed dynamic PSD contains more than 20,000 and at most
  1,000,000 numeric cells
- **THEN** the desktop loads its spectrum, backend band shares and timeline
- **AND** seeking selects the corresponding backend row without rerunning
  the scientific calculation

#### Scenario: Static band share output

- **WHEN** a static PSD preview contains five available band-share values
- **THEN** the desktop exposes those five values to the band-share chart

#### Scenario: Rejected dynamic window

- **WHEN** the user seeks to a rejected window
- **THEN** the spectrum and band-share projection do not retain the previous
  valid window's values

### Requirement: PSD filter controls are independent from trend display range
The PSD detail configuration MUST send high-pass, low-pass, and notch values as
filter parameters. The dynamic trend display range MUST remain a display
contract and MUST NOT overwrite those filter values.

#### Scenario: Dynamic PSD preserves configured filters
- **GIVEN** a user selects high-pass, low-pass, and notch values in the PSD
  detail page
- **WHEN** WPF submits a dynamic PSD Run
- **THEN** it sends the selected filter values unchanged
- **AND** the backend independently returns the fixed 1-50 Hz trend axis

### Requirement: Algorithm-owned WPF run integration
The WPF common Run orchestration SHALL resolve an explicitly registered
algorithm adapter for algorithm-specific input checks and completion
integration. It SHALL NOT add concrete algorithm ID branches for those
responsibilities. Scientific computation SHALL remain in the backend.

#### Scenario: Add an algorithm using existing scalar capabilities
- **WHEN** an algorithm supplies its own input and result adapter and is registered
- **THEN** common Run orchestration invokes that adapter without a new algorithm ID branch
- **AND** the backend request retains the declared algorithm ID and scientific version

### Requirement: Module-owned scalar window adaptation
The IAPF, Peak Frequency and RBP modules SHALL parse their backend window
results and pass generic window rows to the shared playback timeline.
Existing initial-cursor, unavailable-result and rerun behavior SHALL be
preserved during this structural refactor.

#### Scenario: A rejected backend window reaches the cursor
- **WHEN** the cursor reaches a backend-rejected scalar window
- **THEN** the module retains the rejection reason and unavailable value
- **AND** the shared timeline receives the backend window bounds without recomputing science

### Requirement: IAPF fit inspection presents observed and modeled spectra
The standalone and review IAPF detail surfaces SHALL show only the dual fit-inspection view with a readonly actual-ROI badge and no single-channel or COG-mode selector. Its upper plot SHALL show backend log10 PSD over 1–30 Hz and model/background over 3–30 Hz; its lower plot SHALL show backend flattened observed spectrum over 3–30 Hz. Finite Peak and COG positions SHALL be marked on both plots. Live acquisition SHALL retain its separate trend view.

#### Scenario: Render a successful model fit
- **WHEN** the selected IAPF window has valid observed PSD and fit curves
- **THEN** the two plots show the corresponding backend arrays against their declared Hz axes
- **AND** the upper axis is labeled as log10 PSD referenced to V²/Hz and the lower as the log10 observed/background ratio, not as dB or linear residual power
- **AND** reading another saved fit does not start a Run, change the ROI or reset playback

#### Scenario: Display a rejected model fit
- **WHEN** the selected window has a rejected IAPF but valid fitted arrays
- **THEN** the curves remain visible with the rejection reason and a nonnumeric adopted-IAPF field
- **AND** candidate Peak/COG markers are distinguished from an accepted estimate

### Requirement: IAPF diagnostics preserve scientific meanings
The IAPF detail SHALL display adopted value/source, candidate peak center, Gaussian log10 height, Gaussian sigma, COG, their difference, aperiodic exponent/offset, R², log10 MAE, peak quality, Alpha residual ratio, source quality and rejection reason when available. Gaussian sigma SHALL NOT be labeled bandwidth. Raw model coefficients SHALL NOT be presented as clinical confidence or accuracy.

#### Scenario: Explain a weak or absent modeled peak
- **WHEN** the backend adopts COG after a weak or absent Alpha Gaussian
- **THEN** the UI labels the adopted value as a COG fallback and shows the available candidate-peak measurements separately
- **AND** it does not describe COG as a detected Alpha peak

### Requirement: IAPF fit inspection preserves window identity and request ordering
Fit diagnostics SHALL belong to the exact selected Run/session, channel and actual interval. Standalone dynamic inspection SHALL retain its existing cursor-release policy; review SHALL select the current completed window from its full run. Loading SHALL clear preceding fit state. A response for an obsolete selection SHALL NOT replace the current plot.

#### Scenario: Seek before the first complete window
- **WHEN** the cursor precedes the first available complete IAPF window
- **THEN** the view reports no complete window and does not display a later window's fit or scalar

#### Scenario: Rapidly change channel or window
- **WHEN** a new selection is made while a previous diagnostic request is pending
- **THEN** the previous request is cancelled or its late response is discarded
- **AND** plot, diagnostics and displayed range all describe the final selection

#### Scenario: Preserve distinct trend and spectrum ranges
- **WHEN** a live trend and a saved fit inspection show IAPF results
- **THEN** the trend remains fixed to its 8–13 Hz value axis while the spectral views use their declared frequency axes
- **AND** the backend's 7–13 Hz search and original numeric estimates remain unchanged

### Requirement: IAPF plot data are loaded within bounded artifact reads
Opening fit inspection for a completed IAPF Run SHALL read saved, integrity-checked artifacts with explicit shape, unit and cell limits. A missing, invalid or corrupt diagnostic artifact SHALL produce a diagnostic-unavailable state without changing an otherwise valid scalar Run into a failed Run. The client SHALL NOT reconstruct missing fits or silently request fresh EEG analysis.

#### Scenario: Saved diagnostics cannot be read
- **WHEN** a selected window's diagnostic artifact is missing, malformed or fails integrity verification
- **THEN** WPF preserves the saved scalar result and displays a specific diagnostic-unavailable state
- **AND** it does not replace the plot with an earlier window or zeros

#### Scenario: Close a detail panel during loading
- **WHEN** an IAPF detail panel closes or detaches while diagnostics are loading
- **THEN** pending requests are cancelled or ignored and UI resources are released
- **AND** no late response updates another panel or reopens the closed panel

### Requirement: Live IAPF trends distinguish accepted values from retained diagnostics
Live IAPF SHALL default to the backend-adopted Peak/COG presentation, with separate peak lines, COG fallback markers and COG references. Every trajectory SHALL require a Complete point with a finite adopted value. Rejected diagnostic COG values SHALL NOT appear as valid trend points. Method transitions SHALL NOT be joined as a continuous peak line.

#### Scenario: Default trajectory agrees with adopted value
- **WHEN** the backend adopts a 10.25 Hz peak while diagnostic COG is 9.62 Hz
- **THEN** the default main trajectory and adopted numeric field show 10.25 Hz and the COG reference remains 9.62 Hz

#### Scenario: Retained diagnostics do not bypass rejection
- **WHEN** a rejected point has null adopted IAPF but a finite diagnostic COG
- **THEN** peak, COG and comparison trajectories leave a gap at that point
- **AND** available diagnostics remain inspectable without representing a valid estimate
