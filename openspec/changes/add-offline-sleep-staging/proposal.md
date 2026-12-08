# Proposal

## Why

The platform now unifies structured physiological channel identities (`primary_type`, `site`, `secondary_uses`) and reserves multi-role channel resolution in `algorithm_runtime/channel_roles.py`, but lacks an automated sleep staging workflow. Users recording with an EEG cap (optionally using `Fp1`/`Fp2` as `eog_proxy`, and optionally adding a dedicated `EOG` or `chin` `EMG` channel) need an offline, scientifically isolated 30-second AASM 5-stage (`W / N1 / N2 / N3 / R`) sleep staging capability in the Review workspace.

## What Changes

- Add backend dependencies `yasa==0.7.0` and `lightgbm` (CPU-only, zero PyTorch), update `backend/uv.lock` and both `THIRD_PARTY_NOTICES.txt` files, and verify the Windows release includes the classifiers and LightGBM runtime.
- Add a pure scientific sleep staging adapter (`backend/app/scientific/primitives/sleep_staging.py`, version `sleep-staging-yasa-v1`) wrapping `yasa.SleepStaging` (`predict()`, `hypno.proba`, `hypno.sleep_statistics()`) behind an injectable engine boundary.
- Add `SleepStagingService` (`backend/app/services/analysis/sleep_staging_service.py`), Pydantic contracts (`backend/app/models/sleep_staging.py`), and HTTP endpoints (`backend/app/api/sleep_staging.py`):
  - `GET /api/recordings/{recording_id}/sleep-staging/options`
  - `POST /api/recordings/{recording_id}/sleep-staging`
- Read **unfiltered raw wideband physical `V` (`float64`)** signals via `RecordingService.open_access_session(...)`. This preserves `0.4–1 Hz` slow waves for YASA's internal `100 Hz` resampling and `0.4–30 Hz` filtering.
- Resolve input channels via `resolve_recording_roles` and the shared role contract. Select one recommended EEG channel with user override, and support six modality modes (`eeg_eog_emg`, `eeg_eog_proxy_emg`, `eeg_eog`, `eeg_eog_proxy`, `eeg_emg`, `eeg_only`).
- Preserve explicit EDF/BDF physiological type prefixes during import and surface a non-blocking low-amplitude advisory for the EEG and EOG inputs used by the classifier.
- In the import preparation dialog, preview the EDF/BDF header metadata before upload, including recording rate/duration and each signal's label, unit, digital/physical ranges, samples per record, transducer and prefilter. Let users edit the physical min/max for any voltage channel, not only ranges automatically flagged as implausible. Send only changed ranges; block invalid calibration metadata until flagged channels are corrected, persist explicit overrides, and apply them in the shared source reader so every analysis sees the same calibrated `V` samples.
- Add a dockable Review panel (`ReviewAnalysisPanelKind.SleepStaging`), custom WPF `HypnogramChartControl` with bidirectional playback cursor sync, per-epoch 5-stage probability readout, sleep macro statistics grid, modality provenance/warning banner, and `"review.sleep_staging"` registration in `ReviewSessionToolbarFactory`.

## Capabilities

### New Capabilities
- `analysis/offline-sleep-staging`: Backend offline YASA sleep staging engine, raw wideband isolation, role-based channel selection & graceful degradation, scientific gating (`>= 300 s`, `>= 100 Hz`, gap/NaN rejection), bounded caching & invalidation, and HTTP API.
- `desktop/review-sleep-staging`: Offline Review dockable sleep staging panel, channel pickers, 30s Hypnogram visualization with bidirectional cursor sync, per-epoch confidence display, sleep macro statistics, provenance warnings, and toolbar registration.

### Modified Capabilities
<!-- None: no existing capability specs are altered. -->

## Impact

- **Backend**: `backend/pyproject.toml`, `backend/app/main.py`, `backend/app/models/sleep_staging.py`, `backend/app/scientific/primitives/sleep_staging.py`, `backend/app/services/analysis/sleep_staging_service.py`, `backend/app/api/sleep_staging.py`, `backend/app/services/analysis/windows/cache_maintenance.py`, `backend/app/services/recordings/recording_import.py`, `recording_access.py`, recording persistence and migration, and unit/API tests.
- **Desktop**: `Modules/Algorithms/Contracts/SleepStagingContracts.cs`, `Modules/Algorithms/Api/ISleepStagingClient.cs`, `HttpAlgorithmClient.SleepStaging.cs`, `Modules/Review/Analysis/ReviewAnalysisPanelKind.cs`, `Modules/Review/ViewModels/SleepStagingReviewAnalysisViewModel.cs`, `RecordingReviewViewModel.SleepStaging.cs` (and `.Analysis*.cs`), `Modules/Review/Views/HypnogramChartControl.cs`, `SleepStagingReviewAnalysisPanel.xaml(.cs)`, `ReviewSessionToolbarFactory.cs`, `RecordingReviewView.xaml`, `App.xaml.cs`, and new tests.
- **Release and licensing**. `build_release.ps1`, `backend/uv.lock`, `THIRD_PARTY_NOTICES.txt` and `backend/app/THIRD_PARTY_NOTICES.txt`.

## Compatibility, Non-Goals, Scientific-Contract Impact & Migration Strategy

- **Compatibility Impact**: Additive only; existing 13 official algorithms, connectivity endpoints, `.wpf`/EDF recording formats, and viewer display filters remain untouched.
- **Scientific-Contract Impact**: Establishes an explicit raw wideband read path (`open_access_session`) separate from `shared-eeg-preprocessing-v1` (`1–50 Hz`) so YASA receives unfiltered `V` signals; enforces strict no-zero-fabrication gates (`< 300 s`, `< 100 Hz`, source gaps, or non-finite samples return HTTP 409). Never treats `limb_left`/`limb_right` EMG or identical EEG electrodes as chin EMG / EOG.
- **Migration Strategy**. Use in-memory single-flight and a bounded LRU cache, invalidated by recording deletion, channel identity revision and `CacheMaintenanceService`. Add a nullable recording field for explicit physical-range overrides; existing records retain the source header calibration.
- **Non-Goals (Out of Scope for Phase 1)**: Manual 30s epoch editing/persistence, real-time/live sleep staging, spindle or slow-wave event detection, ECG/limb-EMG sleep event scoring, and clinical diagnostic certification.
