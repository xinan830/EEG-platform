# Design

## Context

The platform uses `resolve_recording_roles` and `algorithm_runtime/channel_roles.py` to distinguish EEG, EEG with EOG proxy use, dedicated EOG, ECG and EMG with body-site metadata. The shared `1–50 Hz` preprocessing attenuates `0.4–1 Hz` slow waves relevant to N3 scoring. [Proposal](proposal.md)

## Goals / Non-Goals

**Goals:**
- Provide an offline Review sleep staging capability using **YASA** (`yasa==0.7.0` + `lightgbm`, CPU-only, zero PyTorch, BSD-3/MIT).
- Read unfiltered raw physical `V` (`float64`) signals via `RecordingService.open_access_session(...)`.
- Auto-select one recommended EEG channel with user override and resolve EOG and chin EMG independently across six modality modes.
- Enforce strict scientific gates (`>= 300 s`, `>= 100 Hz`, no source gaps or NaN/Inf) with structured HTTP 409 error codes.
- Render an interactive 30s Hypnogram with bidirectional cursor sync, per-epoch 5-stage probabilities, macro statistics, and provenance warnings in the Review workspace.

**Non-Goals:**
- Manual 30s epoch editing/persistence, real-time/live sleep staging, spindle/slow-wave event detection, ECG/limb-EMG event scoring, or clinical certification.

## Decisions

### 1. Staging Engine Selection: YASA (`yasa==0.7.0` + `lightgbm`)
- Use `yasa.SleepStaging` with an exact packaged model path and read probabilities and statistics from its returned Hypnogram. Select one of `clf_eeg_lgb_0.5.0.joblib`, `clf_eeg+eog_lgb_0.5.0.joblib`, `clf_eeg+emg_lgb_0.5.0.joblib` or `clf_eeg+eog+emg_lgb_0.5.0.joblib` using input presence. YASA 0.7.0's automatic model lookup can match several variants through the same filename prefix. [YASA loader](https://github.com/raphaelvallat/yasa/blob/v0.7.0/src/yasa/staging.py#L408)
- YASA 0.7.0 supports the project's Python 3.10–3.12 range. Resolve and verify the full lockfile and Windows runtime before treating that compatibility as tested. YASA supports CPU execution with MNE Raw input and includes classifiers for EEG, EEG+EOG, EEG+EMG and EEG+EOG+EMG. Verify the resolved dependency versions and bundled classifier assets in the Windows release. [YASA classifier assets](https://github.com/raphaelvallat/yasa/tree/v0.7.0/src/yasa/classifiers)
- **Alternatives Considered**:
  - *U-Sleep / Braindecode*: Requires PyTorch and external/academic weight licensing checks.
  - *GSSC*: Requires PyTorch for default execution.
  - *Luna (`lunapi`)*: GPL-3 licensing conflicts with closed/commercial desktop distribution.
- **Testability**: Wrap `yasa.SleepStaging` behind a lightweight callable boundary in `backend/app/scientific/primitives/sleep_staging.py` so unit tests can verify channel/unit/stage mapping deterministically without slow model runs, alongside a real YASA integration test.

### 2. Raw Wideband Signal Isolation (Avoiding Double-Filtering & Slow-Wave Loss)
- Read raw unfiltered `V` (`float64`) samples directly through `RecordingService.open_access_session(...)`.
  ```text
  RecordingAccessSession (unfiltered V, float64)
    ├─ EEG channel: open_access_session(target_recording, analysis_montage_id=montage_id)
    │    └─ Preserves linear montage reference (e.g. C4-M1, C3-M2, AVG, Raw), NO bandpass
    └─ Optional EOG / Chin-EMG: open_access_session(recording, raw_voltage_channels=True)
         └─ Unprojected raw physical V, NO bandpass
  → mne.io.RawArray (ch_types: eeg / eog / emg, unit V)
  → yasa.SleepStaging (internal 100 Hz resample + 0.4–30 Hz bandpass)
  ```
- Verify that both sessions refer to the same source and sample grid. Read selected channels through the last complete 30-second boundary and validate unavailable intervals and finite samples before inference. Report the trailing unscored duration separately.
- The current EDF/BDF sample reader reports an empty gap list. For this feature, detect discontinuous EDF/BDF and reject imports whose continuity cannot be verified. Keep the WPF sample-counter gap checks.
- **Rationale**: YASA is trained on unfiltered raw signals and explicitly instructs callers *not* to pre-filter or z-score inputs; passing `1–50 Hz` data removes `0.4–1 Hz` N3 delta waves.

### 3. Role-Based Channel Selection and Modality Provenance
- **Decision**: Resolve candidates strictly via `resolve_recording_roles`:
  - **EEG**: Confirmed `eeg` channels, default auto-pick order `C4`, `C3`, `F4`, `F3`, `Cz`, `O2`, `O1`, then first confirmed `eeg`. User may override to any confirmed `eeg` channel.
  - **EOG**: Precedence `(1) explicit override (dedicated_eog or eog_proxy, distinct source electrode from EEG) → (2) first dedicated_eog (preferring left_eye / right_eye) → (3) first eeg + eog_proxy on distinct electrode → (4) None`. Using `"none"` disables EOG explicitly.
  - **Chin EMG**: Precedence `(1) explicit override (primary_type="emg" and site="chin") → (2) first chin_emg → (3) None`. `limb_left` / `limb_right` EMG is never accepted. Using `"none"` disables EMG explicitly.
  - Resolve the primary physical source of EEG from the selected montage formula and compare physical source identifiers to detect EEG/EOG duplication across labels.
  - The request carries optional `montage_id` and `eeg_channel`, plus `eog_source_key` and `emg_source_key`. An omitted selection uses the recommended default. An auxiliary selection of `"none"` disables that input. Explicit auxiliary values use physical source keys returned by options.

  | EEG | EOG | Chin EMG | Response modality | YASA classifier inputs |
  |---|---|---|---|---|
  | Yes | Dedicated | Yes | `eeg_eog_emg` | EEG + EOG + EMG |
  | Yes | Proxy | Yes | `eeg_eog_proxy_emg` | EEG + EOG + EMG |
  | Yes | Dedicated | None | `eeg_eog` | EEG + EOG |
  | Yes | Proxy | None | `eeg_eog_proxy` | EEG + EOG |
  | Yes | None | Yes | `eeg_emg` | EEG + EMG |
  | Yes | None | None | `eeg_only` | EEG |

### 4. Caching, Invalidation & Error Semantics

For plain EDF/BDF imports the shared metadata reader recognizes explicit `EOG`, `ECG` and `EMG` prefixes without renaming or reordering source signals. The physiological identity resolver applies the same rule to already imported labels without rewriting stored recordings, and recognizes the explicitly designated `EMG chin` and `EMG submental` site. Bound snapshots keep their hardware column mapping, and explicit snapshot identities and recording-level corrections still take precedence.

The sleep staging adapter measures median 30-second standard deviation on the exact EEG and EOG source windows submitted to the engine. Values below `3 µV` trigger a provenance advisory, not a signal correction, quality rejection or diagnosis. The existing desktop warning banner displays the advisory.
- Maintain an in-memory bounded LRU with single-flight in `SleepStagingService`, keyed by recording, source hash, actual signal view hash, role fingerprint, selected channels and model identity. Reuse recording invalidation and cache maintenance hooks for deletion, role edits and manual resets. Compare cache generations before publishing in-flight results. Run cold inference under the shared scientific compute coordinator and leave failed results eligible for retry.
- Return 404 for unknown recording IDs, 422 for malformed request bodies and 409 for valid requests incompatible with the recording. Use `PHYSIOLOGICAL_ROLE_UNAVAILABLE`, `SLEEP_STAGING_CHANNEL_INVALID`, `SLEEP_STAGING_RECORDING_TOO_SHORT`, `SLEEP_STAGING_SAMPLING_RATE_TOO_LOW` and `SLEEP_STAGING_SOURCE_GAPS_UNSUPPORTED` as applicable. Return 503 `SLEEP_STAGING_ENGINE_UNAVAILABLE` for a missing runtime or model asset.

### 5. EDF/BDF Header Preview and User Calibration
- The desktop reads only the EDF/BDF header before upload and shows available recording metadata plus every signal's label, unit, digital/physical range, samples per record, sample rate, transducer and prefilter. It does not display patient identifiers.
- Show editable physical min/max fields for every voltage channel, prefilled from the file header. Users may correct a range even when the backend's plausibility gate does not flag it. Non-voltage and annotation signals remain visible but are not calibratable.
- Reject only non-finite, non-increasing, or conservatively implausible voltage ranges; do not infer a correction from observed signal amplitude. Require corrected physical min/max for every flagged channel before publication.
- Send only ranges changed by the user. Validate channel identity, unit and finite ordered bounds at the backend trust boundary. Persist effective non-identity overrides as import metadata. At the shared EDF/BDF sample reader, linearly map the source physical range to the user-confirmed physical range, yielding volts as usual. Preserve original source bytes and labels.
- Include a stable hash of the override mapping in the recording signal-view identity so analysis and preprocessing caches cannot be reused across different calibrations. No automatic gain correction is allowed.

### 6. Module Layout (Strictly `<= 400` Lines per File) & WPF Guardrails
- **Backend**:
  - `backend/app/models/sleep_staging.py`
  - `backend/app/scientific/primitives/sleep_staging.py`
  - `backend/app/services/analysis/sleep_staging_service.py`
  - `backend/app/api/sleep_staging.py`
- **Desktop**:
  - `Modules/Algorithms/Contracts/SleepStagingContracts.cs`
  - `Modules/Algorithms/Api/ISleepStagingClient.cs` & `HttpAlgorithmClient.SleepStaging.cs`
  - `Modules/Review/Analysis/ReviewAnalysisPanelKind.cs` (`SleepStaging`)
  - `Modules/Review/ViewModels/SleepStagingReviewAnalysisViewModel.cs`
  - `Modules/Review/ViewModels/RecordingReviewViewModel.SleepStaging.cs`
  - `Modules/Review/Views/HypnogramChartControl.cs`
  - `Modules/Review/Views/SleepStagingReviewAnalysisPanel.xaml(.cs)`
  - `Modules/Review/Views/ReviewSessionToolbarFactory.cs` (`"review.sleep_staging"`)
- **WPF ComboBox Safety**: All `ComboBox.ItemsSource` collections in `SleepStagingReviewAnalysisViewModel` MUST use explicit `T[]` / `List<T>` arrays (never C# 12 `[...]` collection expressions assigned to `IReadOnlyList<T>`), avoiding Roslyn `<>z__ReadOnlySingleElementList<T>.IList.IndexOf` `InvalidCastException`, and verified with a real `Window.Show() + UpdateLayout()` STA test.

## Result Semantics

Epochs use seconds from the start of the recording and half-open boundaries. At fractional sample rates, the scored prefix includes samples whose timestamps precede the last complete 30-second boundary. Confidence is the probability of the reported stage. TIB uses the scored span. N1/N2/N3/REM percentages use TST, and wake percentage uses TIB. REM latency uses the recording start as its origin, matching YASA. Mark the denominators in the result contract. Map undefined statistics to JSON `null` and display them as unavailable in WPF. Recover the exact model identifier and asset SHA-256, YASA and LightGBM versions, channel identities, montage fingerprint and source identity from the response provenance.

## Risks / Trade-offs

- Whole-night, high-rate recordings can consume substantial memory. At 2048 Hz over eight hours, three float64 channels alone exceed 1 GiB. Read only selected channels, coalesce concurrent identical requests, and measure peak memory on a representative whole-night recording. Preserve the full scored context required by YASA features.
- **[Risk] Missing chin EMG reduces REM vs N1/Wake discrimination** → Mitigation: Surface explicit `modality_mode` badge and provenance warning in both API response and Review panel UI; never fabricate or substitute limb EMG.
- **[Risk] `yasa` transitive dependencies (`antropy`, `pandas`, `scikit-learn`, `lightgbm`) increase backend environment size** → Mitigation: Pin `yasa==0.7.0` and `lightgbm` cleanly in `pyproject.toml`, verify clean `.venv` install and update `THIRD_PARTY_NOTICES.txt`.

## Migration Plan

- Add a nullable recording column for explicit physical-range overrides; existing recordings retain header calibration. Other changes are additive endpoints and a Review panel.
- Rollback: Remove router registration in `backend/app/main.py` and `"review.sleep_staging"` toolbar entry if disabled.
