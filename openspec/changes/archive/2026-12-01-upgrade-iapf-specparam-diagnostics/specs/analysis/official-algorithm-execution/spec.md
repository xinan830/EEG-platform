## MODIFIED Requirements

### Requirement: Official IAPF requires supported Alpha evidence
Official IAPF SHALL fit periodic peaks and a fixed aperiodic background over 3–30 Hz from accepted-window PSD. Estimates SHALL require finite R² >= 0.80 and log10-power MAE <= 0.20. The strongest modeled Gaussian peak in 7–13 Hz SHALL be used when its log10 height is >= 0.20; otherwise COG SHALL require positive linear residual, maximum Alpha log10 excess >=0.05 and residual/background sum >=0.02. Failed estimates SHALL return null with a reason and available diagnostics. COG SHALL NOT be labeled a detected peak.

#### Scenario: Accept a prominent local Alpha peak
- **WHEN** the fit passes both quality thresholds and the highest-height modeled Gaussian peak with center in the inclusive 7–13 Hz range has height at least 0.20
- **THEN** the backend returns its modeled center in Hz with source `peak`
- **AND** it records Gaussian height and sigma with explicit meanings, rather than the previous residual-prominence ratio or width in frequency bins

#### Scenario: Use COG only with sufficient distributed Alpha excess
- **WHEN** the model passes the fit gate but no Alpha Gaussian reaches the peak threshold and its 7–13 Hz positive linear residual has finite nonzero weight, maximum log10 excess >=0.05 and residual/background sum >=0.02
- **THEN** the backend returns its residual-weighted COG with source `cog`
- **AND** the previous 20% background-excess and three-effective-bin COG criteria are not applied
- **AND** the result remains explicitly labeled as a COG fallback rather than a detected Alpha peak

#### Scenario: Reject noise without supported Alpha activity
- **WHEN** the fit is invalid, either fit-quality threshold fails, or neither an accepted peak nor evidence-gated COG is available
- **THEN** the backend returns null with the applicable reason and all available diagnostics
- **AND** numerical positivity alone does not bypass the fit-quality gate
- **AND** neither 10 Hz nor a preceding valid estimate is substituted

#### Scenario: Keep peak and COG disagreement diagnostic
- **WHEN** a fit and Alpha peak pass their acceptance gates but Peak and COG differ by more than the diagnostic agreement threshold
- **THEN** the accepted source remains `peak`
- **AND** the diagnostic quality label and both frequencies remain visible without adding an agreement rejection gate

### Requirement: Official IAPF and Theta/Beta dynamic results require complete analysis windows
IAPF SHALL default to complete 30-second windows and a five-second refresh step. Explicit 20-second windows and one- or two-second steps SHALL remain supported. Theta/Beta SHALL retain its 20-second window and one-second default. They SHALL support the declared 20- and 30-second windows and SHALL NOT publish numeric warm-up values. Complete windows SHALL use shared four-second Hann Welch segments with 50% overlap and the shared quality gate.

#### Scenario: Emit complete TBR windows every second
- **WHEN** a dynamic Theta/Beta run starts at 0 seconds and reaches 20, 21, and 22 seconds
- **THEN** it analyzes 0–20, 1–21, and 2–22 seconds respectively
- **AND** no numeric Theta/Beta value is emitted before the first complete 20-second window
- **AND** Theta/Beta windows begin at the configured analysis start and advance by the selected step

#### Scenario: Emit the first complete IAPF window
- **WHEN** dynamic playback reaches 30 seconds from its configured start with default settings
- **THEN** IAPF is calculated from the 0–30 second window using its fourteen complete Welch segments
- **AND** no IAPF numeric value is published for earlier partial windows

#### Scenario: Advance complete IAPF windows every five seconds by default
- **WHEN** a dynamic IAPF request omits window duration and refresh step over a 0–45 second recording
- **THEN** it emits four complete windows from 0–30 through 15–45 seconds, advancing by five seconds
- **AND** persisted configuration and execution snapshots record 30-second windows and five-second refresh steps

#### Scenario: Advance complete IAPF windows every two seconds by default
- **WHEN** an explicit parameter snapshot supplies 20-second windows and two-second steps, as used by earlier defaults
- **THEN** its 0–30 second range still emits six windows from 0–20 through 10–30 seconds
- **AND** the current 30-second/five-second defaults do not overwrite those explicit parameters

#### Scenario: Advance complete windows every second when selected
- **WHEN** an IAPF request explicitly selects a 20-second window and one-second step and playback reaches 21 and 22 seconds
- **THEN** it uses windows 1–21 and 2–22 seconds respectively
- **AND** persisted parameters preserve the explicit step

#### Scenario: Average only quality-accepted Welch segments
- **WHEN** one or more Welch segments fail quality checks but the window still meets the shared minimum clean-segment ratio
- **THEN** only accepted segment PSDs are averaged before IAPF estimation
- **AND** when the ratio is below the shared threshold, the window is rejected with a null value

#### Scenario: Use the same window policy in Official Run and on-demand execution
- **WHEN** Official Run and on-demand requests omit TBR dynamic window settings
- **THEN** both resolve to the 20-second window and one-second step declared by the TBR module
- **AND** unsupported shorter windows are rejected with a structured configuration error

### Requirement: IAPF live and review display ranges remain independent of scientific search
Live IAPF trends SHALL remain fixed at 8–13 Hz regardless of incoming values. Review SHALL show the saved spectral fit with its declared frequency axes. Scientific search SHALL remain 7–13 Hz and estimates SHALL retain their original Hz values. Numeric results outside the visible axis SHALL remain readable. Changing display mode SHALL NOT recompute results or alter time coordinates, channel order, quality, provenance or Peak/COG fallback semantics.

#### Scenario: Display a low Alpha estimate without rescaling
- **WHEN** a valid 7.5 Hz IAPF estimate arrives in a live trend
- **THEN** the chart remains at 8–13 Hz and the original 7.5 Hz result remains numerically available

#### Scenario: Keep live cadence explicit
- **WHEN** live IAPF omits its step or explicitly selects one second
- **THEN** actual sample windows advance by five seconds or one second respectively
- **AND** provenance declares the resolved step, 50% Welch overlap and two-second internal Welch step

## ADDED Requirements

### Requirement: IAPF preserves the shared spectral input contract during model upgrades
IAPF SHALL use formula-validated posterior ROI spectra, existing 1–50 Hz analysis filtering and notch choices, four-second Hann Welch segments with 50% overlap, and shared segment quality rules. Fitting SHALL consume linear PSD in V²/Hz. The 3–30 Hz model interval SHALL NOT replace the filter range. Channel identities, absolute offline times and live session times SHALL retain their existing meanings.

#### Scenario: Distinguish filtering from fitting
- **WHEN** an IAPF computation uses the new model
- **THEN** provenance declares the effective 1–50 Hz filtering, notch choice, 4 s segments, 50% overlap and 3–30 Hz fit interval separately
- **AND** the algorithm does not apply another 1–30 Hz filter or reference-project-specific bad-span gate

#### Scenario: Preserve dynamic cadence
- **WHEN** IAPF dynamic settings are omitted
- **THEN** the system uses 30 s complete windows advancing by 5 s with no numeric warm-up result
- **AND** explicit supported settings remain effective and are included in execution identity

### Requirement: IAPF fit diagnostics have explicit units and validity
IAPF diagnostics SHALL declare schema, channel, requested/actual range, model identity and validity. Curves SHALL include frequency axes in Hz, observed PSD in V²/Hz, its log10 representation, and fitted aperiodic/full spectra and flattened observed spectrum in log10 space. Missing curves SHALL remain unavailable. JSON SHALL contain no NaN or Infinity. Scalar rejection SHALL NOT hide valid diagnostic curves.

#### Scenario: Inspect a failed quality fit
- **WHEN** fitting completes but R² is below 0.80 or MAE exceeds 0.20
- **THEN** IAPF remains null with `model_r2_below_threshold` or `model_mae_above_threshold`
- **AND** finite observed and fitted curves remain inspectable with their rejected status

#### Scenario: Retain only observed data after a fit failure
- **WHEN** valid observed PSD exists but model fitting fails
- **THEN** observed curves remain available and fitted curves are marked absent
- **AND** no identity line, zero curve or preceding fit is returned in their place

### Requirement: Saved IAPF fit inspections do not recompute results
Completed IAPF runs SHALL retain per-window fit diagnostics as bounded, integrity-checked artifacts. Existing scalar summaries SHALL retain scalar values, source and compact diagnostics. Reading a saved fit or changing the inspected window SHALL NOT read raw EEG, refit the model, or change the scientific run identity. Window metadata SHALL identify the exact source interval.

#### Scenario: Inspect a dynamic window from a completed full run
- **WHEN** a completed IAPF run contains multiple windows and the user inspects one of them
- **THEN** the system loads that window's saved diagnostic arrays within the requested cell limit
- **AND** no new analysis run or model fit is performed

#### Scenario: Preserve full-to-preview data
- **WHEN** a preview window is projected from a completed IAPF full run with matching identities
- **THEN** its scalar value, quality, source, diagnostics and actual range agree with the corresponding saved window
- **AND** diagnostic arrays are not substituted for the scalar `iapf_hz` output

### Requirement: Individualized consumers identify their current IAPF dependency
Individualized BrainBeat and Theta/Beta SHALL use the current shared posterior ROI IAPF core and report its identity, gates and failures. Their metric channels and band formulas SHALL remain unchanged. Scientific/cache identities SHALL change with the IAPF dependency. Classic BrainBeat and standard Theta/Beta SHALL remain independent of IAPF.

#### Scenario: Propagate IAPF rejection to individualized consumers
- **WHEN** a consumer's IAPF estimate fails a fit-quality gate
- **THEN** that individualized result is null with `IAPF_UNAVAILABLE` and the underlying reason
- **AND** its provenance identifies the IAPF dependency and actual input channels

#### Scenario: Preserve consumer input semantics
- **WHEN** individualized BrainBeat uses its ordered Fz/Pz spectra or Theta/Beta uses its selected channel
- **THEN** each preserves its metric input and band formulas while its IAPF dependency uses the validated posterior ROI
- **AND** equal-core identity is not represented as a promise of equal IAPF values for different input spectra

#### Scenario: Keep historical results separate from upgraded caches
- **WHEN** a new-version request has the same recording and user settings as a prior-version run
- **THEN** no old IAPF or dependent individualized result is reused as a current result
- **AND** the historical run's stored data and identity remain unchanged

### Requirement: Concurrent IAPF fits remain isolated and bounded
Concurrent IAPF computations SHALL NOT share mutable fitted model state. Each window SHALL fit its averaged accepted spectrum once; diagnostic inspection SHALL NOT cause a fit per Welch segment. The dependency version and effective model settings SHALL be traceable, and unavailable dependencies SHALL produce an explicit failure rather than switching algorithms.

#### Scenario: Fit two different spectra concurrently
- **WHEN** overlapping requests fit spectra with different Alpha centers
- **THEN** each output and its diagnostic curves match its own isolated fit within the declared numerical tolerance
- **AND** neither output contains parameters from the other request

#### Scenario: Missing fitting dependency
- **WHEN** the required model dependency is missing or its interface is unsupported
- **THEN** the affected computation is explicitly unavailable with a dependency reason
- **AND** it does not switch to the former estimator or a different fitting package


### Requirement: IAPF posterior ROI sources remain verified across fallbacks
IAPF and individualized consumers SHALL prefer same-suffix Pz+Oz, then Pz+time-domain virtualOz=0.5*(O1+O2), with declared posterior or single-channel fallbacks. Virtual signals SHALL be formed after filtering and before Welch; ROI PSDs SHALL be averaged linearly. Available formulas SHALL verify positive roles and hardware/mean reference semantics. A rejected source SHALL NOT reenter through fallback. Suffix grouping SHALL NOT imply identical full reference formulas.

#### Scenario: Reject a misleading fallback name
- **WHEN** a channel named Pz-REF actually has positive Cz and negative Pz and no other validated ROI source is available
- **THEN** configuration fails with a source-validation reason instead of selecting that channel as a single-channel fallback

#### Scenario: Form a virtual posterior source before PSD
- **WHEN** validated same-suffix Pz, O1 and O2 are available without Oz
- **THEN** the backend forms virtual Oz from filtered O1/O2 time signals, estimates its PSD, and averages that PSD with Pz in the linear domain
- **AND** provenance identifies the actual sources, virtual method and aggregation

#### Scenario: Do not replace a missing verified live ROI
- **WHEN** a live window lacks a source required by its configured ROI
- **THEN** it returns unavailable with LIVE_SCALAR_WINDOW_UNAVAILABLE
- **AND** it does not silently choose another source by name
