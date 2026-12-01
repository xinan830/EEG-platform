## MODIFIED Requirements

### Requirement: WPF IAPF detail presents backend-owned result and method
The IAPF detail page SHALL display the backend IAPF value in Hz, Peak/COG source and fit diagnostics. It SHALL show unavailable results without substituting zero or a prior value. It SHALL render only backend-provided observed and fitted spectra with declared units. It SHALL NOT fit, flatten, interpolate or select peaks locally. Missing fit curves SHALL remain absent even when observed PSD is available.

#### Scenario: Static result and unavailable result
- **WHEN** an IAPF Run completes with a finite scalar and method evidence
- **THEN** WPF displays that value, unit, source method, channel and Run context
- **WHEN** the result is unavailable
- **THEN** WPF shows the backend failure state without a numeric value
- **AND** any available observed or rejected fitted curves are labeled with that same failure state

### Requirement: WPF submits static IAPF using a registered channel

WPF SHALL allow static IAPF and submit a registered fallback target, exact time range, algorithm ID and scientific version. The backend SHALL resolve the actual posterior ROI; WPF SHALL hide the single-channel selector and display returned actual sources. Missing or unregistered targets SHALL be rejected.

#### Scenario: Valid IAPF request

- **WHEN** the operator selects IAPF and a valid static time range with a registered fallback target
- **THEN** WPF submits those inputs to one official IAPF Run and displays its backend-resolved ROI

### Requirement: WPF IAPF dynamic trend follows recording time
Dynamic IAPF detail and review SHALL inspect the saved completed window reached by the recording-time cursor, without a trend tab. Live acquisition SHALL retain a separate trend of valid adopted values. Rejected windows SHALL retain reasons and SHALL NOT carry preceding adopted values forward.

#### Scenario: Seek across valid and rejected windows
- **WHEN** the operator seeks through dynamic IAPF windows
- **THEN** the fit inspection selects only windows completed at or before the cursor
- **AND** a rejected current window displays no carried-forward IAPF value

## ADDED Requirements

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
