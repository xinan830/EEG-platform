# Spec Delta

## ADDED Requirements

### Requirement: Resolve requested physiological channel roles at the shared input boundary

The shared algorithm input boundary SHALL resolve requested signal roles from the recording-bound identity snapshot. EEG algorithms SHALL receive ordered EEG-primary channels. Unavailable or ambiguous roles SHALL produce structured unavailability.

#### Scenario: EEG metric uses an EEG channel with EOG-proxy use
- **WHEN** an EEG algorithm requests the EEG role and a channel is marked EEG plus EOG proxy
- **THEN** that channel remains in the EEG input in its declared order

#### Scenario: Algorithm does not request auxiliary channels
- **WHEN** an EEG algorithm requests only EEG signal roles
- **THEN** dedicated EOG, ECG, and EMG channels are excluded from its scientific input

#### Scenario: Required role is absent or ambiguous
- **WHEN** an algorithm requires a role that is unconfirmed, missing, or has conflicting assignments
- **THEN** execution returns a structured unavailable/validation result identifying the role and affected source channels

#### Scenario: Preserve scientific provenance and identity
- **WHEN** an algorithm executes with a resolved physiological channel mapping
- **THEN** its input evidence and cache/run identity include primary type, compatible use/site, the recording snapshot fingerprint, and exact ordered source mapping

### Requirement: Apply auxiliary identity consistently to EEG projections

Offline and live EEG projections SHALL exclude dedicated auxiliary channels from EEG metric and montage source inputs. EEG/EOG proxies remain eligible EEG-primary channels.

#### Scenario: Dedicated auxiliary channel is displayed
- **WHEN** a dedicated EOG, ECG, or EMG channel is enabled for waveform display
- **THEN** it remains excluded from EEG average-reference pools, EEG spherical interpolation, and EEG metric inputs

#### Scenario: Live and offline EEG projection
- **WHEN** the same source-bound identity mapping is used by live and offline analysis
- **THEN** both projections include the same ordered EEG-primary sources and exclude the same dedicated auxiliary sources

#### Scenario: Identity-only change invalidates caches
- **WHEN** a channel's EOG-proxy use changes while its raw source mapping stays the same
- **THEN** the role fingerprint changes and affected prepared-signal and ICA caches are not reused
- **AND** the channel remains in the EEG scientific source projection

### Requirement: Select ICA EOG references by declared identity

ICA reference selection SHALL prefer current-run explicit channels, then configured dedicated EOG, then supported configured EEG proxies. The selected source SHALL be recorded in provenance.

#### Scenario: ICA requests EOG references
- **WHEN** ICA requests EOG artifact references
- **THEN** current-run explicit EOG selections take precedence, followed by configured dedicated EOG and then supported configured EEG EOG proxies
- **AND** an EEG proxy remains in EEG fit/output channels
- **AND** the selected reference source is recorded in provenance

#### Scenario: Legacy frontal EOG proxy fallback
- **WHEN** an older recording has no explicit EOG-proxy declaration and the user explicitly enables `allow_frontal_eog_proxy`
- **THEN** the existing frontal-name compatibility fallback may be used for compatible ICA methods
- **AND** EOG regression continues to reject EEG proxies
