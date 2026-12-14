# Tasks

## 1. Reproducible runtime and model assets

- [x] 1.1 Set the initial YASA baseline to `yasa==0.7.0`, declare LightGBM and regenerate `backend/uv.lock` while preserving Python 3.10–3.12 support. Resolve dependencies and record the tested Windows package versions. Verify the lock for the supported Python range and run import and inference checks in the release runtime.
- [x] 1.2 Bind each input combination to its exact packaged EEG, EEG+EOG, EEG+EMG or EEG+EOG+EMG classifier and include the model identifier and SHA-256 in provenance. Verify the four assets load and that a missing model yields `SLEEP_STAGING_ENGINE_UNAVAILABLE`. Confirm that the model path can only come from the packaged asset mapping.
- [x] 1.3 Update both third-party notices and the PyInstaller collection in `build_release.ps1` for the classifier assets and required native dependencies. Verify required model/runtime assets are present and the frozen backend starts offline; record the isolated Python 3.12.0 build in `packaging-validation.md`.
- [x] 1.4 Run one real YASA inference through the frozen backend with network access disabled, covering the packaged classifier asset and returned epoch/probability contract; evidence is in `packaging-validation.md`.

## 2. Backend contracts and scientific adapter

- [x] 2.1 Define Python request, options, result, epoch, statistics and provenance models in `backend/app/models/sleep_staging.py`. Verify serialized selection states, units, five probability keys, nullable statistics and stable error codes before implementing endpoint behavior.
- [x] 2.2 Implement `sleep-staging-yasa-v1` in `backend/app/scientific/primitives/sleep_staging.py`. Assemble `mne.io.RawArray` in EEG/EOG/EMG order using original-rate `float64` volts and pass it to YASA with an explicit packaged classifier path. Verify the engine receives the original units and a synthetic 0.6 Hz signal survives to the adapter input.
- [x] 2.3 Normalize YASA stage labels and probability column names to `W/N1/N2/N3/R`. Verify row count, label coverage, finite values, probability bounds and sums, plus confidence selected by the predicted stage. Compare statistics to known hypnograms with wake and sleep, and verify all-wake records serialize undefined WASO, SME and SOL as `null`.
- [x] 2.4 Run real YASA against a deterministic 300 s synthetic recording for the four packaged input combinations. Verify ten epochs per combination and confirm that inference runs through each intended classifier. Use the injectable adapter for remaining service and API tests.

## 3. Recording inputs, eligibility and modality selection

- [x] 3.1 Build candidates from `resolve_recording_roles` and the recording access catalogue. Map a montage EEG output through its positive source electrode and formula to a confirmed EEG identity. Match EOG and chin EMG to raw physical source keys. Verify native or original column identity survives display aliases and that an EOG proxy sharing the EEG positive source is rejected.
- [x] 3.2 Apply stable defaults and overrides. Rank primary EEG by `C4/C3/F4/F3/Cz/O2/O1`, then stable recording order. Prefer dedicated eye channels, then an eligible EEG proxy, then no EOG. Pick only chin EMG. Cover all six modes in tests, including `eeg_emg` with EOG absent or disabled, limb EMG excluded and explicit invalid choices rejected.
- [x] 3.3 Read only selected inputs through `RecordingService.open_access_session`. Use the selected analysis montage for EEG and `raw_voltage_channels=True` for EOG and EMG. Verify matching source identity, sample extent, rate, channel order and volts across readers. Cover default and alternate WPF montage, imported continuous EDF/BDF and a known unconfirmed source.
- [x] 3.4 Derive complete 30 s epochs from sample count and rate at recording time zero, then report the unscored tail. Reject recordings below 300 s or 100 Hz and reject source gaps or non-finite samples in the scored prefix. Verify a 299.99 s rejection, a 300 s success, a trailing remainder, a WPF counter gap and discontinuous EDF/BDF handling. Reject discontinuous EDF/BDF whose timing cannot be verified by the available reader.
- [x] 3.5 Document the path from physical channel identities and raw wideband samples to YASA, plus the six modes and statistics definitions. Verify that Review display settings, ICA and other analysis filters cannot enter this request.

## 4. Service, HTTP integration and cache lifecycle

- [x] 4.1 Implement the options endpoint with the selected montage, eligible candidates, recommended defaults, effective modality and preflight status. Verify the endpoint can answer without reading the full recording or calling the engine.
- [x] 4.2 Implement the whole-recording POST and register the router and service in `backend/app/main.py`. Verify 200 on success, 404 for a missing recording, 409 for recording or channel eligibility conflicts, 422 for malformed inputs and 503 for missing runtime or model assets. Use the shared structured API error envelope.
- [x] 4.3 Add bounded in-memory result caching and single-flight execution. Key by source identity, role revision, resolved montage fingerprint, resolved channel identities and model/runtime identity. Use the shared scientific compute coordinator for cold runs. Verify that equivalent requests share one fit, different inputs produce different keys, failed fits can be retried, and partial work stays out of the cache.
- [x] 4.4 Connect the existing recording invalidation listener and cache-maintenance callback. Recheck context before publishing results from an in-flight fit. Verify cache recomputation after identity edits, deletion and manual clear, including an edit racing a cold fit.

## 5. WPF Review panel and hypnogram

- [x] 5.1 Add `SleepStagingContracts.cs`, `ISleepStagingClient.cs` and `HttpAlgorithmClient.SleepStaging.cs`. Verify both routes, selections, null statistics, errors and cancellation against the backend contract. Give the whole-recording request a separate timeout and tune it from the long-recording measurement.
- [x] 5.2 Add the Review ViewModel and integrate the shared recording and montage registration flow. Load options on panel entry and recompute when eligible selections change. Use cancellation and revision checks on recording, montage, identity and channel changes, plus panel closure. Verify that a late response cannot replace newer state.
- [x] 5.3 Add the dockable panel, register `review.sleep_staging` in the session toolbar and Ctrl+K, and use concrete `T[]` or `List<T>` selector sources. Verify entry, docking and selector bindings in a real STA `Window.Show() + UpdateLayout()` test.
- [x] 5.4 Draw the full 30 s step hypnogram with synchronized waveform cursor and epoch click-to-seek. Render five probabilities, modality warnings, sleep statistics and explicit unavailable states. Verify exact epoch boundaries, no active epoch in the trailing remainder, click-to-seek, all-wake statistics and stale chart cleanup.

## 6. End-to-end acceptance

- [x] 6.1 Run the targeted sleep staging, physiological identity and cache-maintenance backend suites and matching WPF tests. Run file-size and whitespace checks plus `openspec validate add-offline-sleep-staging --strict`.
- [ ] 6.2 Exercise the built backend from offline Review with eligible WPF and continuous EDF/BDF inputs. Verify the common EEG plus proxy and dedicated auxiliary paths, a short-recording rejection (the previously measured 149.982 s ICA sample is suitable for this failure case), montage switching and repeat analysis after cache clearing.
- [x] 6.3 Record cold and warm timings and peak process memory on a representative long 200 Hz recording. Inspect and confirm the service reads only the selected EEG and auxiliary channels; record duration, rate, mode, and observed memory. Evidence: `real-recording-validation.md`.
- [ ] 6.4 Measure a high-rate recording or reproducible high-rate equivalent and use it with task 6.3 to document the supported memory envelope and request timeout.

## 7. Imported PSG identity and amplitude follow-up

- [x] 7.1 Preserve explicit EDF/BDF physiological type prefixes and the explicitly declared chin site while keeping source names, order and identity override precedence. Verify EDF and BDF imports.
- [x] 7.2 Show the selected EEG/EOG low-amplitude advisory in staging provenance without changing the samples or model. Verify the stage output and advisory on imported data.
- [x] 7.3 In the import preparation dialog, read and display available EDF/BDF recording and per-signal header metadata before upload; prefill editable physical min/max for every voltage channel, not only flagged ranges. Send only changed ranges, allow valid-channel overrides even when the source range passes plausibility checks, and retain the gate requiring corrections for flagged channels. Verify EDF/BDF headers, preview fields, ±25→±250 calibration, unchanged imports, channel order, cache identity and unpublished failure behavior.

## Workflow follow-up

- Archive `add-offline-sleep-staging` with the OpenSpec archive workflow after implementation and user review are complete.
