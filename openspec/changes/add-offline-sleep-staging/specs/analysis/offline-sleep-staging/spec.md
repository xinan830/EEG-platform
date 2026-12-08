# Spec Delta

## Purpose

Defines backend offline 30-second AASM 5-stage sleep staging, raw wideband signal isolation, role-based channel selection with graceful degradation, scientific validation gates, bounded caching, and HTTP API contracts.

## ADDED Requirements

### Requirement: EDF/BDF Physical-Range Validation and Explicit Calibration
Before publishing an EDF/BDF import, the system SHALL validate its physical voltage ranges. It MUST NOT infer corrections from signal amplitude. Flagged ranges require user-confirmed per-channel bounds, which SHALL be persisted, applied by the shared sample reader, and included in signal identity.

#### Scenario: Valid source ranges import unchanged
- **WHEN** every voltage channel has a finite increasing physical range within supported bounds and no overrides are supplied
- **THEN** the file is imported with its source header calibration unchanged

#### Scenario: Invalid or implausible source range blocks publication with diagnostics
- **WHEN** a voltage channel has a non-finite, non-increasing, or implausible physical range and no complete override is supplied
- **THEN** import returns a structured calibration-required response containing the affected source channel, unit and declared range
- **AND** the staged source is not published or registered

#### Scenario: User-confirmed range is applied consistently
- **WHEN** the user supplies finite increasing physical minimum and maximum values in the channel's original header unit for every flagged channel
- **THEN** the source digital values are linearly mapped to the confirmed physical range and exposed as `float64` volts to every downstream reader
- **AND** the original EDF/BDF bytes and header remain unchanged

#### Scenario: Calibration changes source identity
- **WHEN** the same file is imported with different explicit range overrides
- **THEN** its scientific signal-view identity differs, preventing preprocessing and analysis cache reuse across calibrations

### Requirement: Raw Wideband Signal Isolation for Sleep Staging
Sleep staging SHALL read unfiltered raw physical `V` (`float64`) signals directly from the recording source and MUST NOT consume the `1–50 Hz` scientific preprocessing pipeline output.

#### Scenario: Unfiltered wideband signal preserves sub-1 Hz slow waves
- **WHEN** offline sleep staging executes on a recording while `1–50 Hz` preprocessing is used by other algorithms
- **THEN** the sleep staging pipeline reads unfiltered physical `V` (`float64`) samples for the selected EEG channel (with linear montage projection if selected) and optional auxiliary channels without applying a `1 Hz` high-pass filter before staging

### Requirement: Role-Based Channel Selection and Graceful Modality Degradation
The system SHALL discover and validate sleep staging inputs exclusively from recording-bound physiological channel identities across six explicit modality modes (`eeg_eog_emg`, `eeg_eog_proxy_emg`, `eeg_eog`, `eeg_eog_proxy`, `eeg_emg`, `eeg_only`) and MUST NOT infer roles from arbitrary labels or array positions during staging.

#### Scenario: Explicit EDF/BDF channel type prefixes survive import
- **WHEN** the source includes explicitly prefixed voltage channels such as `EOG horizontal`, `ECG Lead I` or `EMG submental`
- **THEN** import preserves their source labels and order and records the declared physiological type, including the explicit chin site for `EMG chin`/`EMG submental`, without assigning a chin site to other EMG channels
- **AND** an explicit recording identity correction or imported identity snapshot takes priority over the inferred source metadata

#### Scenario: Auto-selection with EEG and Fp1/Fp2 EOG proxy when chin EMG is absent
- **WHEN** a recording has confirmed `eeg` channels (preferring `C4`, `C3`, `F4`, `F3`, `Cz`, `O2`, `O1`), at least one `eeg` channel marked `eog_proxy` on a distinct electrode, and no `chin` EMG channel
- **THEN** the system selects one recommended primary EEG channel, selects the `eog_proxy` channel as the EOG input, omits EMG, reports `modality_mode = "eeg_eog_proxy"`, and emits explicit provenance warnings noting the missing chin EMG

#### Scenario: Confirmed chin EMG remains available without EOG
- **WHEN** a recording has confirmed EEG and chin EMG and EOG is unavailable or explicitly disabled
- **THEN** the system uses the EEG + EMG classifier, reports `modality_mode = "eeg_emg"`, and includes a warning for the absent EOG input

#### Scenario: Limb EMG and identical EEG-EOG electrodes are never substituted
- **WHEN** a recording has `limb_left` or `limb_right` EMG channels without `chin` EMG, or when a user requests the identical source electrode as both EEG and EOG
- **THEN** auto-selection excludes limb EMG from chin EMG and rejects conflicting explicit EOG overrides with HTTP 409 `SLEEP_STAGING_CHANNEL_INVALID`

#### Scenario: Missing or unconfirmed EEG role fails explicitly
- **WHEN** a recording has zero confirmed `eeg` channels
- **THEN** sleep staging options report unavailability and execution returns HTTP 409 `PHYSIOLOGICAL_ROLE_UNAVAILABLE`

### Requirement: Scientific Duration, Sampling Rate, and Continuity Gates
Sleep staging SHALL enforce minimum recording duration (`>= 300 s`, i.e., `>= 10` complete 30-second epochs), minimum sampling rate (`>= 100 Hz`), and continuous finite sample coverage across all scored 30-second epochs, without fabricating zero values.

#### Scenario: Recording shorter than 300 seconds is rejected
- **WHEN** sleep staging is requested on a recording shorter than `300 s`
- **THEN** the API returns HTTP 409 with error code `SLEEP_STAGING_RECORDING_TOO_SHORT`

#### Scenario: Sampling rate below 100 Hz is rejected
- **WHEN** sleep staging is requested on a recording whose sampling rate is below `100 Hz`
- **THEN** the API returns HTTP 409 with error code `SLEEP_STAGING_SAMPLING_RATE_TOO_LOW`

#### Scenario: Source gaps or non-finite samples are rejected without zero-filling
- **WHEN** any selected channel contains a source recording gap or non-finite (`NaN`/`Inf`) sample within `[0, epoch_count * 30s)`, or a discontinuous EDF/BDF source lacks verifiable continuity
- **THEN** the API returns HTTP 409 with error code `SLEEP_STAGING_SOURCE_GAPS_UNSUPPORTED` and does not zero-fill missing samples

#### Scenario: Trailing remainder shorter than 30 seconds is reported explicitly
- **WHEN** a recording has `>= 300 s` total duration and a trailing remainder shorter than `30 s`
- **THEN** the system scores all complete 30-second epochs on the recording clock, including at fractional sample rates, and reports `trailing_unscored_s` from the last complete boundary

### Requirement: Canonical 30-Second Hypnogram, Probabilities, Statistics, and Provenance API
The backend SHALL expose `GET /api/recordings/{recording_id}/sleep-staging/options` and `POST /api/recordings/{recording_id}/sleep-staging` returning canonical AASM stages (`W`, `N1`, `N2`, `N3`, `R`), per-epoch 5-stage probabilities, sleep macro statistics, and full input provenance. Epoch boundaries use absolute seconds from recording start and form half-open intervals.

#### Scenario: Successful sleep staging response structure
- **WHEN** `POST /api/recordings/{recording_id}/sleep-staging` succeeds
- **THEN** the response returns 30-second epochs (`epoch_index`, `start_s`, `end_s`, `stage`, `confidence`, `probabilities`), sleep macro statistics (`tib_min`, `spt_min`, `tst_min`, `waso_min`, `sleep_efficiency_pct`, `sleep_maintenance_efficiency_pct`, `sleep_onset_latency_min`, stage durations/percentages, `epoch_count`), and provenance including source and montage identity, role fingerprint, selected channels, modality, runtime versions, classifier identifier and SHA-256, unscored tail duration and warnings
- **AND** confidence equals the probability of the reported stage, and `rem_latency_min` measures from recording start to the first REM epoch or is `null` if no epoch is REM

#### Scenario: Persistently low EEG or EOG input amplitude is reported without correction
- **WHEN** the median standard deviation across complete 30-second source epochs for the selected EEG or EOG is below the `3 µV` advisory threshold
- **THEN** response provenance includes the affected role, its channel, the measured amplitude and threshold in `µV`, and an advisory to check signal units and gain
- **AND** staging continues with the same model and input samples, without applying automatic gain correction, and this screen does not apply to chin EMG

#### Scenario: Model returns an incomplete probability row
- **WHEN** a probability row omits or duplicates a canonical stage
- **THEN** the API returns HTTP 503 with error code `SLEEP_STAGING_ENGINE_UNAVAILABLE`

#### Scenario: Undefined sleep statistics are represented explicitly
- **WHEN** the model labels every complete epoch as wake
- **THEN** total sleep time is zero and undefined metrics such as SOL, WASO and SME are JSON `null`

#### Scenario: Options endpoint exposes available role channels and pre-flight eligibility
- **WHEN** `GET /api/recordings/{recording_id}/sleep-staging/options` is called
- **THEN** the response lists confirmed EEG, dedicated EOG, EOG-proxy, and Chin-EMG channel candidates, recommended defaults, predicted `modality_mode`, and any pre-flight blocking issues (such as duration `< 300 s` or missing EEG role)

#### Scenario: Recording fails preflight eligibility
- **WHEN** a registered recording fails an eligibility gate
- **THEN** options returns HTTP 200 with a structured blocking issue, and execution returns HTTP 409 with a stable error code

#### Scenario: Recording or request is invalid
- **WHEN** a client refers to an unknown recording or supplies malformed request data
- **THEN** the API returns HTTP 404 for the unknown recording or HTTP 422 for malformed request data, using the platform error envelope

#### Scenario: Runtime or model asset is unavailable
- **WHEN** staging cannot start because its runtime or packaged classifier is unavailable
- **THEN** the API returns HTTP 503 with error code `SLEEP_STAGING_ENGINE_UNAVAILABLE`

### Requirement: Bounded Result Caching and Deterministic Invalidation
Sleep staging results SHALL be cached with single-flight deduplication keyed by recording identity, source hash, role fingerprint, actual montage view identity, selected channels, and engine and model identity. The system MUST invalidate results when channel identities change, caches are cleared, or the recording is deleted.

#### Scenario: Cache invalidates on channel identity change or cache maintenance
- **WHEN** a recording's channel identities are updated or cache maintenance clears analysis caches
- **THEN** subsequent `POST /api/recordings/{recording_id}/sleep-staging` requests recompute against the current configuration, and invalidated in-flight results cannot satisfy those requests or repopulate the cleared cache
