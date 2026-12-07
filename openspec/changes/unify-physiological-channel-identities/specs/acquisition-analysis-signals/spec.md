# Spec Delta

## ADDED Requirements

### Requirement: Bind physiological identity snapshot to acquired signal sources

Acquired recordings SHALL retain the physiological identity and secondary-use mapping from the channel profile active when recording began. The mapping SHALL align with stable source identity and order and remain independent of montage formulas and display selection.

#### Scenario: Start recording with configured auxiliary channels
- **WHEN** acquisition starts with EEG, EEG/EOG-proxy, and dedicated auxiliary identities in the selected channel profile
- **THEN** the recording metadata contains that exact mapping for its source channels and the raw sample stream remains unchanged

#### Scenario: Profile changes after recording
- **WHEN** a device profile is edited after a recording has completed
- **THEN** the completed recording continues to resolve identities from its captured snapshot

#### Scenario: Snapshot and signal source disagree
- **WHEN** a recorded snapshot's source identity, order, or `NativeChannelIndex` alignment against the physiological analog input subset of `manifest.Channels` disagrees with the acquired signal manifest
- **THEN** scientific registration fails with a structured mismatch and does not infer replacements

### Requirement: Use one WPF identity snapshot source

For `.wpf` recordings, `HardwareConfiguration.channel_configuration_snapshot_json` SHALL be the sole identity snapshot, covering the physiological analog input subset aligned by `NativeChannelIndex` against `manifest.Channels` (non-physiological trigger, counter, impedance, and motion rows remain outside the snapshot). Post-recording corrections SHALL NOT rewrite `manifest.json`.

#### Scenario: Read a WPF acquisition identity snapshot
- **WHEN** an acquired `.wpf` recording is opened for scientific analysis
- **THEN** identities are read from `HardwareConfiguration.channel_configuration_snapshot_json` and aligned by `NativeChannelIndex` to the physiological analog inputs in `manifest.Channels`
- **AND** no second identity mapping is read from `manifest.Channels`

#### Scenario: Correct identity after recording
- **WHEN** a user corrects a recorded channel identity after acquisition
- **THEN** the correction is saved in the source-hash-bound sidecar and `manifest.json` remains unchanged

#### Scenario: Legacy WPF recording without channel snapshot
- **WHEN** an older `.wpf` recording has no `HardwareConfiguration.channel_configuration_snapshot_json`
- **THEN** registration and analysis preserve its legacy compatibility fallback without rejecting the recording
- **AND** any present snapshot that disagrees with the manifest still fails with a structured mismatch
