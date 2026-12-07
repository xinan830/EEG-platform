# Tasks

## 1. Identity contract and compatibility baseline

- [ ] 1.1 Add versioned structured identity fields (`primary_type` in `eeg | dedicated_eog | ecg | emg | unconfirmed`, optional `site`, `secondary_uses`) to desktop/API contracts (`artifact_references.py`, `PreprocessingContracts.cs`, `HttpAlgorithmClient.Preprocessing.cs`) and the EDF/BDF export-reimport metadata contract (`export_channel_identity_json` in `recording_import.py` and `HttpResearchProjectClient.cs`), and verify round-trip serialization for EEG, EEG with EOG-proxy use, dedicated EOG, ECG, chin EMG, limb EMG, and unconfirmed identities.
- [ ] 1.2 Add compatibility fixtures and focused tests proving legacy device profiles default to their existing EEG interpretation with byte-identical `ChannelConfigurationFingerprint`, legacy `eog`/`ecg` recording roles remain dedicated auxiliary channels, and old snapshots are not rewritten on read.
- [ ] 1.3 Add validation tests for incompatible type/use/site combinations and channels not declared as physiological analog inputs, verifying structured channel-specific errors; do not use voltage units alone to infer eligibility.

## 2. Device channel profile editing

- [ ] 2.1 Extend the existing profile model and mapper with primary physiological type, compatible site, and secondary-use fields while preserving source index, acquisition kind, display choice, montage mapping, and electrode location; preserve the exact legacy fingerprint for default EEG identities and verify legacy profile load/save tests.
- [ ] 2.2 Add identity controls to the existing channel configuration editor for device-declared physiological analog rows, including EEG plus EOG proxy, dedicated EOG side, ECG, and chin/limb EMG; verify trigger, counter, impedance, and motion rows cannot be assigned these identities and eligibility is not inferred from `V` units alone.
- [ ] 2.3 Include identity edits in draft validation, dirty-state detection, and the profile fingerprint; verify an identity-only edit marks the profile unsaved and changes its fingerprint without changing unrelated channel fields.
- [ ] 2.4 Document the operator-facing identity meanings and save behavior in the channel configuration help; verify the documented choices match the profile validation rules.

## 3. Acquisition-bound identity snapshot

- [ ] 3.1 Extend the existing `HardwareConfiguration.channel_configuration_snapshot_json` with selected profile identities for the physiological analog input subset aligned by `NativeChannelIndex` against `manifest.Channels`, as the single `.wpf` identity snapshot source; verify recording start preserves exact mapping and raw sample bytes/order without duplicating identity in `manifest.Channels`.
- [ ] 3.2 Validate the acquired snapshot against the physiological analog input subset of `manifest.Channels` at registration, returning a structured mismatch for missing, duplicate, non-physiological-input, reordered, or source-mismatched channels (without requiring 1:1 count equality with trigger/counter/impedance/motion rows); preserve legacy compatibility fallback for older `.wpf` recordings lacking `channel_configuration_snapshot_json`, and verify post-recording correction does not rewrite `manifest.json`.
- [ ] 3.3 Verify profile edits after recording start do not alter the completed recording's identity snapshot, and document the immutable snapshot boundary in the acquisition metadata contract.

## 4. Recording identity storage and resolution

- [ ] 4.1 Extend the existing source-hash-bound recording identity sidecar to read legacy roles and explicitly save the versioned type/use representation, including EMG with optional site; verify source-hash and source-column mismatch rejection and that reading legacy data does not rewrite it.
- [ ] 4.2 Implement one backend resolver using the defined priority of explicit recording correction, acquisition profile snapshot, source metadata, then unconfirmed, aligned by stable source identity while preserving channel order; verify source-priority, duplicate-source, missing-source, and no-name-inference cases. Read `.wpf` identity only from `HardwareConfiguration.channel_configuration_snapshot_json`.
- [ ] 4.3 Return per-channel primary type, compatible uses/site, identity source, and stable source key from the resolver, with structured unavailable/error details for invalid mappings; verify resolver tests for EEG, EEG/EOG proxy, dedicated EOG/ECG, EMG with unspecified site, chin/limb EMG, and unconfirmed channels. Preserve explicit EDF/BDF `emg` metadata without guessing its body site.
- [ ] 4.4 Update recording metadata, import confirmation, and EDF/BDF export-reimport APIs (`export_channel_identity_json`) to expose and preserve the structured mapping (`dedicated_eog`, `emg`, `site`, `secondary_uses`) while keeping raw labels and order intact without triggering `CHANNEL_IDENTITY_INVALID`; verify API contract tests for acquired, imported-unconfirmed, explicitly confirmed, and export-reimported recordings.

## 5. Shared scientific input and ICA integration

- [ ] 5.1 Replace consumer-specific role interpretation with the shared backend resolver at offline EEG input projection; verify existing EEG channel order and values stay stable while dedicated EOG/ECG/EMG remain excluded from EEG metric inputs. Keep new resolver logic in a separate module so `recording_channel_roles.py` stays within the 400-line soft limit and `recording_import.py` / `recording_access.py` stay within their registered `docs/code-size-policy.json` caps (`450` / `455` lines).
- [ ] 5.2 Update live desktop EEG projection (`HttpLiveSampleAccessBridge` and `LiveMontageCoordinator`) to filter dedicated EOG/ECG/EMG using the same active channel profile snapshot; verify live and offline EEG channel projections remain identical.
- [ ] 5.3 Exclude dedicated EOG/ECG/EMG from EEG average-reference pools and EEG spherical-interpolation inputs even when waveform display is enabled; retain EEG/EOG proxies as EEG-eligible sources and verify montage derivation/geometry tests.
- [ ] 5.4 Adapt ICA EOG reference precedence to current-run explicit selection, configured `dedicated_eog`, supported configured EEG `eog_proxy`, then explicit legacy frontal-name fallback only when no proxy declaration exists; keep EOG regression proxy rejection, retain proxies in EEG fit/output, record chosen reference provenance, and surface resolved default references in `ArtifactRemovalStepDialog` without repeating identity setup.
- [ ] 5.5 Include primary type, uses/site, resolved identity fingerprint, and ordered source mapping in prepared-signal and ICA cache identity, queued-run validation, provenance, and open-session mutation checks; verify changing only `eog_proxy` invalidates affected caches while the proxy remains in `scientific_channel_names`.
- [ ] 5.6 Document the shared identity resolver contract and its limits for future algorithm consumers; verify documentation does not imply sleep-stage algorithms or clinical validation are included.

## 6. Recording-level identity correction workflow

- [ ] 6.1 Upgrade and reuse the existing recording-level `ChannelIdentityDialog` (`ReviewPreprocessingViewModel`) for both imported-recording confirmation and post-recording `.wpf` correction, supporting primary type, compatible site, and secondary uses bound to source hash and raw channel identity/index while keeping source labels/order visible; verify corrections remain attached to the exact source after reopen and cannot be applied to a different source hash.
- [ ] 6.2 Verify importing without metadata or confirmation leaves roles unconfirmed, while explicit confirmation updates resolver results and affected cache/run identity without modifying source recordings.

## 7. Integration verification

- [ ] 7.1 Run focused desktop profile/acquisition/live-projection/recording identity tests and focused backend resolver/registration/export-reimport/legacy-wpf/ICA/cache tests; verify all pass without running unrelated full suites by default.
- [ ] 7.2 Run `openspec validate --strict` and the applicable file-size and diff hygiene checks; verify all change artifacts validate and changed files satisfy the project limits.
