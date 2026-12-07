# Proposal

## Why

Channel physiological identities are currently assigned in a recording-scoped ICA/preprocessing dialog, while device channel profiles own labels and display settings. This duplicates setup across recordings and cannot represent a channel such as Fp1 as EEG that may also serve as an EOG proxy; the current mutually exclusive `eeg/eog/ecg` roles can instead remove it from EEG analysis.

## What Changes

- Make the device channel configuration the default place to assign physiological signal type and secondary analysis uses for declared physiological analog inputs, while retaining source channel labels, acquisition kind, display selection, and electrode location as separate concepts. Do not infer physiological inputs from voltage units alone.
- Carry the selected identity/use mapping into the existing immutable acquisition snapshot as its single source of truth, and expose it through one backend-owned resolver for EEG analysis, ICA artifact references, and future sleep-stage inputs.
- Keep per-recording confirmation/correction for imported recordings and explicitly version/read existing identity snapshots without silently changing their meaning.
- Add dedicated EMG identity with anatomical use (at minimum chin and limb) and left/right EOG roles; allow EEG channels to be marked as EOG proxies without removing them from EEG inputs. Preserve explicitly declared EMG metadata on import while leaving anatomical site unspecified until confirmed.
- Keep sleep staging itself, new signal-processing formulas, and clinical interpretation out of scope.

## Capabilities

### New Capabilities
- `signal/physiological-channel-identity`: Define stable physiological channel identity, secondary uses, shared resolution, and compatibility behavior.

### Modified Capabilities
- `desktop/channel-configuration-draft`: Add editable identity/use fields to device-specific channel profiles and their change/fingerprint behavior.
- `data/recordings`: Persist immutable recording-bound identity snapshots while preserving source order and legacy recordings.
- `acquisition-analysis-signals`: Carry the selected device profile's identity snapshot with acquired recordings and validate it against source channels.
- `analysis/algorithm-runtime`: Let algorithm input declarations resolve EEG and auxiliary roles through the shared identity contract with explicit unavailable behavior.

## Impact

- WPF channel profile/domain/editor, profile serialization and fingerprinting, acquisition-start snapshot, upgraded recording-level identity correction UI (`ChannelIdentityDialog`) for both imported-recording confirmation and post-recording correction, live EEG projection parity, EDF/BDF export-reimport identity metadata, and related desktop/API contracts.
- Backend recording metadata resolution, identity persistence/validation, scientific channel projection, ICA reference selection, cache/run source identity, and algorithm input boundary.
- Existing recordings and source samples remain unchanged. Legacy mutually exclusive `eog`/`ecg` identities retain their dedicated-channel meaning; old profiles default to their current EEG interpretation, and default EEG identities preserve existing channel-configuration fingerprints. The change does not alter scientific formulas or Viewer display filtering.
- No new dependency. Sleep-stage computation and scoring are non-goals; this creates reusable channel-role inputs only.
