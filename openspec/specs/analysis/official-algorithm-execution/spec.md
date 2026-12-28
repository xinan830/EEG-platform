# analysis/official-algorithm-execution Specification

## Purpose
在可追溯 Run 管线中执行已验证的官方 IAPF 与个体化 Theta/Beta，
同时保留明确逻辑通道映射、质量门和既有离线频谱数学契约。
## Requirements
### Requirement: Run official IAPF and individualized Theta/Beta

The system SHALL execute official IAPF, Theta/Beta, RBP and FAA through their
own registered backend modules and the existing Run lifecycle. Validated montage inputs
SHALL include persisted explicit analysis snapshots as well as acquisition snapshots;
their source and immutable content identity SHALL remain traceable.

#### Scenario: Declare module responsibilities
- **WHEN** the platform registers IAPF and individualized Theta/Beta
- **THEN** Algorithm modules SHALL declare their client-safe inputs, including historical montage and output-channel mapping, output unit/shape, time semantics and quality behavior.
- **AND** The backend SHALL project the selected montage in V/float64 from immutable recorded source channels before algorithm preprocessing.
- **AND** Each module SHALL retain its own mathematical formula and quality rules.

#### Scenario: Select an executable official algorithm

- **WHEN** a client selects a catalog item marked runnable and a validated
  historical montage output
- **THEN** it submits only the parameters declared by that item's backend
  schema
- **AND THEN** the Run records the actual montage, source mapping, output
  evidence and module identities

#### Scenario: Preserve a specialized algorithm contract

- **WHEN** RBP, FAA, IAPF or Theta/Beta execute under a selected montage
- **THEN** each algorithm retains its own mathematical formula and quality
  rules over the projected signal
- **AND THEN** the shared runtime does not coerce multi-value RBP or paired FAA
  into an unrelated single-channel scalar contract

#### Scenario: Static IAPF

- **WHEN** a valid recording, one selected historical montage output, and
  analysis range are submitted for iapf
- **THEN** the completed Run returns IAPF in Hz, the selected resolved output,
  spectral evidence, quality, algorithm identity, and an Artifact

#### Scenario: Dynamic Theta/Beta

- **WHEN** a valid recording, one selected historical montage output, and
  dynamic theta_beta configuration are submitted
- **THEN** the Run returns real window bounds and one individualized ratio per
  refresh point without fabricating values for rejected windows
- **AND THEN** every point's trend time is the end of its actual analysis
  window, not the window centre

#### Scenario: Dynamic warm-up before the selected analysis window fills

- **WHEN** playback has reached at least one complete 4 s Welch segment but
  less than the selected dynamic analysis-window duration
- **THEN** the Run evaluates the available real EEG range and returns the
  result as an explicitly marked warm-up point
- **AND THEN** once the configured analysis window is available, subsequent
  points use the fixed trailing window ending at the playback time

#### Scenario: Inspect a dynamic point

- **WHEN** a completed dynamic official Run is opened in the read-only debug
  workbench
- **THEN** its latest point includes backend-returned sampling rate, filter,
  Welch, frequency-axis, PSD, and quality evidence for that exact window

#### Scenario: Upgrade the persisted dynamic-result contract

- **WHEN** the official dynamic-result evidence or time-anchor contract changes
- **THEN** the Run cache identity changes with it
- **AND THEN** a result persisted under the prior contract is retained only as
  historical evidence and is never reused as the upgraded result

#### Scenario: Missing logical mapping

- **WHEN** Theta/Beta is requested without a global semantic mapping but with a
  validated explicitly selected montage output
- **THEN** the Run uses the explicitly selected resolved output
- **AND THEN** it does not return OFFICIAL_CHANNEL_MAPPING_REQUIRED or infer a
  channel by position or alias

#### Scenario: Dynamic Theta/Beta on one source channel

- **WHEN** a valid recording, one selected historical montage output sourced
  from O2, and dynamic Theta/Beta config are submitted
- **THEN** each returned point records its actual window range and reports one
  Theta/Beta value sourced from the resolved O2 output
- **AND THEN** the system does not relabel O2 as Oz, compute Fz/Pz/Oz role
  outputs, or average any channels outside the selected montage formula

#### Scenario: Unavailable dynamic point

- **WHEN** a dynamic window fails the PSD quality gate, lacks IAPF, or has an
  invalid Beta denominator
- **THEN** that point's value is null with a stable backend reason and is
  never represented as zero

### Requirement: Catalog state matches executable scope

The official catalog SHALL derive availability and runnable state from each
installed validated runtime module rather than an obsolete algorithm-name
allowlist. IAPF, Theta/Beta, FAA and offline Brainbeat SHALL be available and
runnable when their corresponding validated modules are installed. This
offline capability SHALL NOT enable a stateful realtime Brainbeat path.

#### Scenario: Read catalog after the cutover

- **WHEN** a client requests the official catalog with the validated IAPF, Theta/Beta, FAA and offline Brainbeat modules installed
- **THEN** those entries are available and runnable for their declared modes
- **AND** each reports its module-owned scientific and implementation identity
- **AND** offline Brainbeat availability does not claim realtime IAPF-lock or EMA support

### Requirement: Execute classic and individualized BrainBeat with distinct scientific contracts

Official Run SHALL execute classic `brainbeat` and
`brainbeat_individualized` through distinct current runtime modules and
configuration identities. Classic BrainBeat SHALL return absolute Fz 4–8 Hz
power divided by absolute Pz 8–12 Hz power and SHALL not require IAPF. The
individualized variant SHALL retain its IAPF-relative relative-power
calculation and return null when IAPF or effective bands are unavailable.

#### Scenario: Resolve BrainBeat inputs
- **WHEN** a BrainBeat run is requested
- **THEN** Both SHALL use explicit distinct Fz/Pz source mappings, shared preprocessing and Welch quality rules, and the selected window's actual range.
- **AND** Historical stored Run payloads SHALL remain unchanged and SHALL NOT be recomputed or reinterpreted.

#### Scenario: Create a classic BrainBeat Run
- **WHEN** a valid recording and explicit distinct Fz/Pz channels are submitted for classic BrainBeat
- **THEN** the Run reports fixed bands, absolute intermediate powers, a dimensionless ratio, quality, actual range, and current scientific identity
- **AND** missing IAPF does not reject the classic result

#### Scenario: Create an individualized BrainBeat Run
- **WHEN** a valid recording and explicit distinct Fz/Pz channels are submitted for the individualized variant
- **THEN** the Run uses its IAPF-relative bands and relative-power denominators
- **AND** unavailable IAPF yields null with a stable structured reason

#### Scenario: Reject incomplete or aliased role mappings
- **WHEN** a Run omits Fz or Pz, maps both roles to one source, or names an unavailable source channel
- **THEN** the request fails with a structured validation error
- **AND** the runtime does not infer or substitute either channel

#### Scenario: Preserve previously stored BrainBeat evidence
- **WHEN** a historical BrainBeat Run created before this change is read
- **THEN** the API returns its stored scientific identity and value without rewriting it
- **AND** new requests use only current classic or individualized identities

### Requirement: Use the declared BrainBeat dynamic policy for Run and on-demand windows

Official Run and on-demand execution for each BrainBeat identity SHALL default
to a 20-second trailing window and one-second step. Supported window values
SHALL be 10, 20, and 30 seconds. No numeric warm-up result SHALL be emitted
before a complete selected window exists. Every dynamic result SHALL carry the
backend-computed absolute start/end range and endpoint time.

#### Scenario: Align Run and review calculations
- **WHEN** Official Run and on-demand review use the same BrainBeat identity, source channels, preprocessing, and actual range
- **THEN** numerical values, quality, and calculation evidence match within the declared validation tolerance

#### Scenario: Reject an unsupported BrainBeat window
- **WHEN** a request supplies a BrainBeat dynamic window outside the declared supported values
- **THEN** the request fails with a structured configuration error
- **AND** the runtime does not silently clamp or substitute a different window

### Requirement: Preserve scientific contracts
Official IAPF and Theta/Beta SHALL reuse frozen offline spectral preprocessing, quality gates, units, and time-window semantics. IAPF SHALL estimate its value from the PSD averaged across accepted Welch segments in the current analysis window.

#### Scenario: Select frequency mode
- **WHEN** Theta/Beta resolves the requested bands
- **THEN** Theta/Beta SHALL support two explicit frequency modes on the same selected raw channel: standard mode SHALL use Theta `[4,8]` Hz and Beta `[13,30]` Hz; individualized mode SHALL estimate IAPF for the current window and use Theta `[IAPF-6,IAPF-4]` Hz and Beta `[IAPF+2,30]` Hz.
- **AND** The lower Theta edge SHALL NOT be clamped.
- **AND** An unavailable IAPF or band outside the actual frequency axis SHALL produce a null result with a structured reason.
- **AND** The default frequency mode SHALL be standard.

#### Scenario: IAPF uses averaged window PSD
- **WHEN** a complete dynamic IAPF window contains multiple quality-accepted Welch segments
- **THEN** the backend averages those segment PSDs before fitting the aperiodic background and estimating Alpha frequency
- **AND** it does not average per-segment IAPF estimates

#### Scenario: Standard Theta/Beta does not depend on IAPF
- **WHEN** standard Theta/Beta is requested for a valid spectrum
- **THEN** the backend integrates 4–8 Hz Theta and 13–30 Hz Beta power from the selected channel
- **AND** an unavailable IAPF does not prevent this result

#### Scenario: Individualized Theta/Beta uses the declared IAF-relative bands
- **WHEN** individualized mode returns a valid IAPF of 10 Hz
- **THEN** the backend integrates Theta from 4–6 Hz and Beta from 12–30 Hz
- **AND** it records the IAPF, effective bands, and ratio calculation evidence

#### Scenario: Match static and dynamic windows
- **WHEN** static Theta/Beta and a dynamic Theta/Beta point use the same mode, selected channel, and identical actual range
- **THEN** their IAPF when applicable, band powers, quality, effective bands, and ratio match within the algorithm validation tolerance

#### Scenario: Reject an unavailable IAPF
- **WHEN** the IAPF fit produces no accepted Peak or COG after the shared PSD quality gate passes
- **THEN** the output is `null` with its backend reason and is never zero

#### Scenario: Do not clamp individualized band edges
- **WHEN** individualized mode returns an IAPF of 8 Hz and the frequency axis covers 2–30 Hz
- **THEN** the backend uses Theta 2–4 Hz and does not shift the lower edge to 4 Hz

#### Scenario: Reject an unavailable or unintegrable individualized band
- **WHEN** IAPF is unavailable or a requested band is outside the actual frequency axis
- **THEN** the backend returns null with a structured reason and never emits zero as a substitute

#### Scenario: Match static and dynamic windows
- **WHEN** static Theta/Beta and a dynamic Theta/Beta point use the same mode, selected channel, and identical actual range
- **THEN** their IAPF when applicable, band powers, quality, effective bands, and ratio match within the algorithm validation tolerance

#### Scenario: Official IAPF rejects unsupported Alpha evidence
- **WHEN** neither PAF nor COG passes its declared Alpha-evidence criterion after the shared PSD quality gate passes
- **THEN** the backend returns null with an Alpha-estimate rejection reason and retains diagnostic evidence

#### Scenario: Reject an unavailable IAPF
- **WHEN** the IAPF fit produces no accepted Peak or COG after the shared PSD quality gate passes
- **THEN** the output is `null` with its backend reason and is never zero

### Requirement: Official IAPF requires supported Alpha evidence
Official IAPF SHALL fit periodic peaks and a fixed aperiodic background over 3–30 Hz from accepted-window PSD. Estimates SHALL require finite R² >= 0.80 and log10-power MAE <= 0.20. The strongest modeled Gaussian peak in 7–13 Hz SHALL be used when its log10 height is >= 0.20; otherwise COG SHALL require positive linear residual, maximum Alpha log10 excess >=0.05 and residual/background sum >=0.02. Failed estimates SHALL return null with a reason and available diagnostics.

#### Scenario: Distinguish Alpha estimates
- **WHEN** IAPF reports a center of gravity
- **THEN** COG SHALL NOT be labeled a detected peak.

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

### Requirement: PSD exposes standard band shares in structured results
The official PSD structured result MUST expose `band_share` in the fixed order
Delta, Theta, Alpha, Beta, Gamma, with unit `ratio`. Static output MUST use
five values and dynamic output MUST use one five-value row per analysis window.

#### Scenario: Render band shares without client recomputation
- **WHEN** a clean PSD run completes
- **THEN** the structured preview contains `band_share`
- **AND** its values are backend-computed relative powers
- **AND** the calculation trace declares the band names and ranges

### Requirement: Isolate algorithm spectral preprocessing from display filters

Official spectral algorithms SHALL receive analysis preprocessing settings through their algorithm request/configuration contract. Review waveform filter controls SHALL NOT modify algorithm inputs, preprocessing, run identity, cache identity, or result provenance. The shared spectral baseline SHALL cover 1–50 Hz with a default 50 Hz notch, while each algorithm retains its declared analysis window, Welch segmentation, target frequencies, bands, and quality rules.

#### Scenario: Configure spectral processing
- **WHEN** a compatible algorithm exposes preprocessing settings
- **THEN** Compatible user-facing algorithm configurations SHALL permit an explicit notch-off choice.

#### Scenario: Display filter changes during algorithm analysis
- **WHEN** the user changes review waveform filters and submits an official spectral run
- **THEN** the run uses its algorithm-owned preprocessing configuration
- **AND** the display filter values do not appear in its request or provenance.

#### Scenario: Compare notch-on and notch-off runs
- **WHEN** a user executes the same compatible algorithm and range once with default notch and once with notch disabled
- **THEN** each run records its own effective preprocessing settings and distinct run identity
- **AND** each preserves the algorithm's window, Welch parameters, target range, and quality policy.

#### Scenario: Preserve algorithm-specific analysis window
- **WHEN** two spectral algorithms use different declared window lengths or Welch parameters
- **THEN** the shared spectral service computes each request with its declared values
- **AND** the shared preprocessing baseline does not overwrite either configuration.

### Requirement: IAPF live and review display ranges remain independent of scientific search
Live IAPF trends SHALL remain fixed at 8–13 Hz regardless of incoming values. Review SHALL show the saved spectral fit with its declared frequency axes. Scientific search SHALL remain 7–13 Hz and estimates SHALL retain their original Hz values. Numeric results outside the visible axis SHALL remain readable. Changing display mode SHALL NOT recompute results or alter time coordinates, channel order, quality, provenance or Peak/COG fallback semantics.

#### Scenario: Display a low Alpha estimate without rescaling
- **WHEN** a valid 7.5 Hz IAPF estimate arrives in a live trend
- **THEN** the chart remains at 8–13 Hz and the original 7.5 Hz result remains numerically available

#### Scenario: Keep live cadence explicit
- **WHEN** live IAPF omits its step or explicitly selects one second
- **THEN** actual sample windows advance by five seconds or one second respectively
- **AND** provenance declares the resolved step, 50% Welch overlap and two-second internal Welch step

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
