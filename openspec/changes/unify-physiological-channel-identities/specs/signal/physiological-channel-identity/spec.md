# Spec Delta

## Purpose

Defines explicit physiological identities and auxiliary uses for voltage channels so acquisition, recording review, EEG analysis, artifact handling, and future sleep analysis consume one source-bound description without inferring identity from channel labels.

## ADDED Requirements

### Requirement: Separate physiological type from secondary channel uses

Each configured physiological analog input SHALL have one primary type and compatible secondary uses. EEG/EOG proxies SHALL remain EEG inputs; dedicated EOG, ECG, and EMG SHALL remain auxiliary. EMG MAY specify chin or limb; EOG MAY specify left/right placement.

#### Scenario: EEG channel also serves as eye-movement proxy
- **WHEN** an operator marks Fp1 as EEG with EOG-proxy use
- **THEN** Fp1 remains in EEG analysis inputs and is available to algorithms that request an EOG reference

#### Scenario: Dedicated auxiliary channel
- **WHEN** an operator marks a physiological analog input as dedicated EOG, ECG, chin EMG, or limb EMG
- **THEN** it is excluded from EEG metric inputs and remains available under its declared auxiliary identity

#### Scenario: Incompatible identity and use
- **WHEN** a profile assigns an EOG-proxy use to a non-EEG channel or a body site incompatible with its signal type
- **THEN** validation rejects the profile with a structured, channel-specific error

### Requirement: Restrict identity and montage inputs to configured source roles

Identity controls SHALL be limited to device-declared physiological analog inputs. Dedicated auxiliaries SHALL be excluded from EEG average-reference and spherical-interpolation inputs regardless of waveform display selection. Live and offline projections SHALL use the same identity mapping.

#### Scenario: Dedicated auxiliary channel in montage derivation
- **WHEN** a dedicated EOG, ECG, or EMG channel is marked for waveform display
- **THEN** it is excluded from EEG average-reference source pools and EEG spherical-interpolation inputs
- **AND** an EEG channel with EOG-proxy use remains eligible as an EEG source

### Requirement: Resolve identities from source-bound snapshots

Physiological identity SHALL be resolved from an explicit device-profile snapshot bound to the acquired recording, imported source metadata, or an explicit recording-level confirmation. Resolution SHALL use stable source channel identity and preserve source order; it SHALL NOT guess roles from channel names or array positions.

#### Scenario: Read an acquired recording snapshot
- **WHEN** an algorithm opens a recording with a valid channel-configuration identity snapshot
- **THEN** the resolver returns one identity/use entry aligned with each source channel and identifies the snapshot in provenance

#### Scenario: Source channel does not match the snapshot
- **WHEN** a snapshot references a missing, duplicate, non-voltage, or source-mismatched channel
- **THEN** the operation fails with a structured identity error and does not fall back to name-based guesses

#### Scenario: Identity is unconfirmed
- **WHEN** an operation requires a physiological role that remains unconfirmed
- **THEN** it reports that role as unavailable and identifies the channel requiring confirmation

### Requirement: Preserve existing identity snapshots

Existing profile and recording identity snapshots SHALL remain readable without changing their meaning. Legacy `eog` and `ecg` identities SHALL retain their dedicated auxiliary-channel semantics; missing new fields SHALL use documented compatibility defaults, and source samples SHALL remain unchanged.

#### Scenario: Read a legacy device profile
- **WHEN** a saved channel profile has no physiological identity fields
- **THEN** its existing EEG channel entries retain the current EEG interpretation and remain editable

#### Scenario: Read a legacy recording identity
- **WHEN** a recording contains a legacy mutually exclusive EOG or ECG identity
- **THEN** the resolver treats that channel as dedicated auxiliary input and does not reinterpret it as an EEG proxy

#### Scenario: Upgrade identity metadata
- **WHEN** the current application reads or writes an identity snapshot using a newer schema
- **THEN** it preserves recording/source identity and raw samples and does not rewrite the recording source file
