# Design

## Context

See `proposal.md` for motivation. Device profiles currently describe acquisition channels, labels, display choices, and electrode locations; acquisition already serializes the selected profile into WPF recording metadata. Separately, recording-scoped identity sidecars and imported metadata expose mutually exclusive EEG/EOG/ECG roles, and the backend uses those roles to select scientific EEG channels and ICA references. Keep scientific processing in the backend, raw channel order and units explicit, and the source recording immutable.

## Goals / Non-Goals

**Goals:**
- Make the selected device profile the default identity source for newly acquired recordings, while allowing explicit recording-level corrections and imported-source confirmation.
- Preserve the distinction between primary signal type and secondary use, especially EEG that may also serve as EOG reference.
- Route role selection through one backend resolver and include the resolved identity mapping in cache/run provenance.
- Preserve historical recordings and the current scientific formulas.

**Non-Goals:**
- Implement sleep staging, sleep scoring, new filters, ICA formulas, or clinical interpretation.
- Rework montage formulas, channel labels, display inclusion, or physical acquisition channel kinds.
- Infer physiological identity from labels or automatically reclassify legacy recordings.

## Decisions

### Identity data is separate from acquisition and display data

Extend the per-channel profile entry with a primary physiological type (`eeg`, `dedicated_eog`, `ecg`, `emg`, `unconfirmed`), an optional compatible site (`left_eye`, `right_eye`, `chin`, `limb_left`, `limb_right`), and a bounded secondary-use set (initially `eog_proxy`, valid only for `eeg`). Keep acquisition kind, raw/native index, electrode label, enabled-for-display, montage mapping, and electrode position as their existing independent fields. Offer identity editing only for channels the device descriptor declares as physiological analog inputs. Do not infer eligibility from a `V` unit alone; trigger, counter, impedance, and motion channels remain outside this editor.


The device profile binds entries to its existing device signature and native channel indices. For `.wpf` recordings, `HardwareConfiguration.channel_configuration_snapshot_json` is the single identity snapshot source, covering the device-declared physiological analog input subset (`Reference`/`Bipolar`) aligned by `NativeChannelIndex` against `manifest.Channels` (which also contains `Trigger`, `SampleCounter`, impedance, and motion rows rather than a 1:1 count match with the snapshot); do not duplicate identity fields in `manifest.Channels`. Historical `.wpf` recordings that predate `channel_configuration_snapshot_json` retain their legacy compatibility fallback when no snapshot is present; strict mismatch rejection applies whenever a snapshot is present and disagrees with the manifest. `manifest.json` participates in source-hash validation, so post-recording corrections remain in the existing source-hash-bound sidecar and never rewrite the manifest. For imported recordings, bind confirmations to the source file hash and raw channel identity/index, not to normalized display labels alone.

### Identity source priority is explicit

Resolve in this order: (1) explicit recording-level correction, (2) immutable acquisition profile snapshot, (3) source-provided import metadata, then (4) unconfirmed. A later edit to a device profile never changes an existing recording. Recording-level correction remains an explicit operation and changes the scientific identity fingerprint; it does not rewrite raw samples.

### Keep one backend-owned role resolver

The resolver returns per-source primary type, compatible uses/site, identity source, stable source key, and preserved source order. EEG projections include only EEG-primary channels, including EEG/EOG proxies. Dedicated EOG/ECG/EMG remain available for declared auxiliary consumers but are not supplied to EEG metrics by default. Dedicated EOG/ECG/EMG must not enter the EEG average-reference source pool or EEG spherical-interpolation inputs, even when enabled for waveform display; EEG/EOG proxies remain EEG channels and retain existing EEG eligibility. Offline EEG projection is enforced in the backend (`recording_access.py` / shared resolver), while live EEG projection filters dedicated auxiliaries on the desktop live-analysis bridge (`HttpLiveSampleAccessBridge` / `LiveMontageCoordinator`) using the same active channel profile snapshot so live and offline EEG inputs stay identical.

ICA reference selection follows this precedence: explicit EOG channels selected for the current run; configured dedicated EOG channels; configured EEG channels with `eog_proxy` use when the ICA method supports proxies; then the existing frontal-name compatibility fallback only for legacy recordings with no explicit proxy declaration and only when the user explicitly enables `allow_frontal_eog_proxy`. EOG regression continues to reject EEG proxies. A proxy remains in EEG fit/output channels. Record the selected reference source in provenance.

Missing, duplicate, contradictory, non-physiological-input, or source-mismatched identities fail or return a structured unavailable result at the existing trust boundary. Do not silently fall back to source names, channel order, or a stale profile. `role_fingerprint` includes primary type, compatible uses/site, and the ordered stable source mapping so identity-only changes invalidate prepared-signal and ICA caches, queued-run validation, provenance, and open-session mutation checks. The channel-configuration fingerprint must preserve its exact legacy digest for entries whose effective identity is the default EEG with no site or secondary use; append identity data only for explicit non-default identity/use/site values.

### Store snapshots with their current owners

Keep device defaults in existing local device-specific channel profile JSON and the applied profile in the current WPF acquisition manifest; do not add a global application-wide channel map or a new database table. Keep explicit recording corrections in the existing source-hash-bound sidecar pattern, upgraded to a versioned type/use representation. Imported source metadata remains with its recording; confirmation overlays are source-hash-bound. The backend/desktop API DTOs (`artifact_references.py`, `PreprocessingContracts.cs`, `HttpAlgorithmClient.Preprocessing.cs`) and the EDF/BDF export-reimport metadata contract (`export_channel_identity_json` in `recording_import.py` and `HttpResearchProjectClient.cs`) synchronously adopt the canonical structured fields (`primary_type` in `eeg | dedicated_eog | ecg | emg | unconfirmed`, optional `site`, `secondary_uses`) without silent dual-writing, while legacy v1 sidecar and legacy import `eog` values map to `dedicated_eog` on read without rewriting old data. Upgrade and reuse the existing recording-level `ChannelIdentityDialog` (`ReviewPreprocessingViewModel`) for both imported-recording confirmation and post-recording `.wpf` correction rather than introducing a second parallel identity dialog, and surface resolved default references in `ArtifactRemovalStepDialog` from the unified snapshot without repeating identity setup.

### Preserve legacy meaning without data rewrite

Profiles without new fields load with the existing EEG interpretation for their current EEG-capable entries, and their default EEG identity must produce the exact legacy `ChannelConfigurationFingerprint` bytes. A v1 recording sidecar value of `eog` or `ecg` maps to a dedicated auxiliary identity; it never becomes an EEG proxy. A v1 `eeg` remains EEG, and `unconfirmed` remains unconfirmed. Imported explicit `emg` metadata maps to EMG with site unspecified until the user confirms a site. Read old data without rewriting it; write the new schema only when a user explicitly saves a new or corrected mapping. No source-file or database migration is required.

**Alternative considered:** keep identity exclusively in the ICA dialog and let each algorithm configure its own channels. Rejected because it repeats setup and leaves channel inclusion inconsistent across EEG algorithms. **Alternative considered:** treat names such as Fp1 as automatic EOG proxies. Rejected because labels do not establish physical wiring and would create unverified scientific inputs.

## Risks / Trade-offs

- [Device descriptors may not distinguish every auxiliary voltage input from ordinary EEG] → Offer identity choices only for verified voltage-bearing inputs; keep unknown hardware capability unconfirmed and surface the exact source channel instead of guessing.
- [Legacy v1 EOG entries are mutually exclusive and cannot express a proxy] → Preserve them as dedicated EOG; users can explicitly correct them to EEG plus EOG-proxy after inspecting the physical wiring.
- [A profile can be edited while a recording or analysis is active] → Capture an immutable profile snapshot at start and include the identity fingerprint in existing stale-input and cache checks.
- [Legacy channel-configuration hashes may invalidate existing montage profiles] → Keep the exact legacy digest for default EEG entries and test old profiles before enabling identity-aware fingerprints.
- [A rollback to an older desktop build may ignore newly added JSON fields when saving] → Keep additive fields optional, retain pre-upgrade profile files, and document that rollback must not edit/save upgraded profiles.
- [Secondary roles may later be mistaken for a sleep-staging montage] → Keep site/use metadata distinct from derivation formulas; sleep algorithms must declare their montage/reference inputs separately.

## Migration Plan

1. Add optional identity fields to device profile entries and structured recording identity contracts; verify existing profile and v1 sidecar reads before changing projections.
2. Update the channel configuration editor, save/fingerprint logic, and acquisition snapshot so new recordings capture the selected profile identity.
3. Implement the shared backend resolver and adapt recording projection, import confirmation, ICA references, algorithm input validation, and provenance/cache identity.
4. Keep old sidecars read-only compatible; only write the new version on explicit save. Do not modify raw recordings or mass-rewrite profiles.
5. If rollback is needed, stop identity edits on the newer profile format and restore the preserved local profile file; recording snapshots and raw source bytes remain untouched.

## Validation Strategy

Run the narrow tests first: profile JSON/fingerprint and draft-change tests; acquired WPF snapshot alignment tests; v1 identity compatibility and source-hash mismatch tests; shared resolver tests for EEG, EEG+EOG proxy, dedicated EOG/ECG/chin/limb EMG; ICA input/reference parity; cache/run invalidation after identity correction; and a recording-byte immutability assertion. Then run the focused channel configuration, recording identity, preprocessing/ICA, and algorithm-runtime suites. Do not claim sleep-stage or clinical validation.
