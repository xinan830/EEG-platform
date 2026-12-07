# Spec Delta

## ADDED Requirements

### Requirement: Configure physiological identities with device channel profiles

The desktop SHALL let an operator save a physiological type and compatible secondary uses for device-declared physiological analog inputs in a device-specific channel profile. Identity edits SHALL participate in unsaved-change detection; label, acquisition kind, display selection, and electrode location SHALL remain independent.

#### Scenario: Open a legacy profile
- **WHEN** an operator opens a saved profile without physiological identity fields
- **THEN** existing EEG-capable voltage rows default to the current EEG behavior and can be saved without forcing unrelated edits

#### Scenario: Edit and save an identity
- **WHEN** an operator changes a channel from EEG to dedicated chin EMG or adds EOG-proxy use to an EEG channel
- **THEN** the profile is marked unsaved, validation checks the type/use combination, and saving persists the identity against that device channel

#### Scenario: Physiological analog eligibility
- **WHEN** a trigger, counter, impedance, motion, or otherwise undeclared input is shown in the device profile
- **THEN** the editor does not offer physiological identity controls even if its reported unit is `V`

### Requirement: Preserve channel profile fingerprint compatibility

The channel-configuration fingerprint SHALL remain byte-identical to its legacy value for default EEG identities. Explicit non-default identity, site, or use SHALL change the fingerprint.

#### Scenario: Identity-only edit
- **WHEN** an operator changes physiological identity while keeping label, display selection, electrode location, and montage mapping unchanged
- **THEN** the profile fingerprint changes and downstream acquisition snapshots use the updated identity

#### Scenario: Preserve legacy channel-configuration fingerprint
- **WHEN** a legacy channel configuration is loaded with no identity fields and resolves to default EEG entries
- **THEN** its fingerprint is byte-identical to the fingerprint produced by the prior schema

#### Scenario: Explicit identity changes fingerprint
- **WHEN** a configured channel receives a non-default identity, site, or secondary use
- **THEN** the profile fingerprint changes
