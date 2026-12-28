# Montage and reference baseline

## Purpose

Define channel mapping, display montage, and analysis reference as explicit and separate concepts.
## Requirements
### Requirement: Preserve requested channel order

The system SHALL match requested channel labels case-insensitively and return matched source labels in exactly the requested order.

#### Scenario: Request a non-source order

- **WHEN** a client requests `Oz,Fz,Pz`
- **THEN** output channels are ordered `Oz,Fz,Pz` using the source file's original label spelling

### Requirement: Validate semantic channel mappings

The current mapping SHALL require distinct Fz, Pz, and Oz source channels and SHALL allow F3 and F4 only as a pair.

#### Scenario: Save an incomplete asymmetry pair

- **WHEN** only F3 or only F4 is provided
- **THEN** the system rejects the mapping with a validation error

### Requirement: Preserve distinct montage outputs with shared electrode roles

The system SHALL identify a montage input by its output ID and formula. Multiple
distinct outputs MAY share the same positive-electrode role when their formulas
differ; validation SHALL require output IDs to be unique and each output/role
pair to match the selected montage snapshot.

#### Scenario: Request a longitudinal bipolar montage with repeated positive electrodes

- **WHEN** PSD or RBP requests every available output from a longitudinal bipolar montage
- **AND** the montage contains outputs such as `Fp1-F7` and `Fp1-F3`
- **THEN** both outputs are accepted as distinct algorithm inputs with role `Fp1`
- **AND** the signal reader applies each output's own saved formula
- **AND** duplicate output IDs or output/role pairs that disagree with the saved montage are rejected.

### Requirement: Separate display montage from analysis reference

The system SHALL keep the acquisition montage, the recording-review workspace selection, and
immutable analysis provenance distinct. Within one active recording-review workspace, the
selected montage snapshot SHALL be the shared source for waveform display and algorithm input
mapping; algorithm panels SHALL NOT keep an independent montage selection.

#### Scenario: Resolve the analysis reference
- **WHEN** an algorithm detail workspace prepares analysis
- **THEN** Other algorithm-detail workspaces SHALL use an explicit selected analysis montage and SHALL NOT infer it from waveform display state.
- **AND** Scientific requests SHALL identify the exact selected snapshot and resolved input mapping, while acquisition snapshots and completed historical Runs remain immutable.

#### Scenario: Select an average workspace montage

- **WHEN** the user changes the recording-review workspace montage to average reference
- **THEN** waveform display and algorithm input mapping both use that average-reference snapshot
- **AND** any subsequent scientific request uses a new identity for the selected mapping

#### Scenario: Select an analysis montage in the algorithm detail

- **WHEN** the user changes the algorithm analysis montage from REF to AV
- **THEN** the corresponding recorded source mapping is projected for analysis
- **AND** the analysis request and provenance identify AV
- **AND** the viewer display montage remains independent

#### Scenario: Change montage while viewing a review algorithm panel

- **WHEN** the user changes the montage from an algorithm panel in recording review
- **THEN** the single workspace selection changes
- **AND** waveform display and every algorithm panel observe that same selection

#### Scenario: Preserve acquisition and historical provenance

- **WHEN** a review workspace selects a montage other than the acquisition montage
- **THEN** the raw recording and acquisition snapshot remain unchanged
- **AND** completed historical results retain their original montage provenance

#### Scenario: A selected montage cannot map a required input

- **WHEN** the selected workspace snapshot cannot provide a required source or semantic role
- **THEN** the operation reports a structured unavailable or validation reason
- **AND** it does not infer another montage or substitute a positional channel

### Requirement: Reject missing montage inputs

The system SHALL reject a montage or analysis request whose required source channels do not exist rather than substituting a positional channel.

#### Scenario: Request an unavailable named channel

- **WHEN** a requested scientific channel cannot be matched to a source label
- **THEN** the operation returns a validation failure and does not calculate from another channel

### Requirement: Validate reusable channel configurations before publication

The desktop SHALL validate a channel configuration before saving or applying
it. A valid profile SHALL contain the complete compatible EEG input set,
unique native input indexes, unique non-empty electrode labels, unique display
orders, and at least one displayed channel. Every displayed channel SHALL have
an electrode label.

#### Scenario: An invalid profile is applied

- **WHEN** a profile has duplicate labels, duplicate display orders, an unnamed displayed channel, or no displayed channel
- **THEN** application fails before the current applied snapshot changes
- **AND** the previously applied snapshot remains current.

### Requirement: Applied channel status identifies exact content

The desktop SHALL distinguish an exact applied channel snapshot from a saved
profile with the same identifier but different semantic content.

#### Scenario: An applied profile is edited and saved

- **WHEN** the catalogue profile keeps its identifier but its mapping, display selection, order, REF location, or GND location changes
- **THEN** the profile is marked as having unapplied changes
- **AND** it is not represented as the exact current snapshot until explicitly applied.

### Requirement: Montage profiles disclose source snapshot currency

A saved montage SHALL retain its immutable channel-configuration snapshot and
SHALL disclose whether that snapshot matches the current catalogue profile,
the source profile has changed, the source profile was removed, or the current
device is incompatible.

#### Scenario: A source channel profile changes

- **WHEN** a channel profile used to create a montage is edited without recreating the montage
- **THEN** the montage retains its original source snapshot
- **AND** the catalogue marks the montage source as modified rather than silently treating it as synchronized.

### Requirement: Referenced channel signal definitions are immutable

After any saved montage references a user channel profile, the desktop SHALL
reject in-place changes to its input mapping, electrode labels, display
selection, display order, hardware REF/GND locations, device compatibility, or
deletion. The profile name and description MAY change because they do not alter
signal identity.

#### Scenario: An operator edits a referenced channel profile

- **WHEN** one or more montage profiles reference the channel profile
- **THEN** its signal-bearing controls are read-only
- **AND** a signal-bearing change submitted through another path is rejected by the business rule
- **AND** name or description changes remain allowed.

#### Scenario: An operator deletes a referenced channel profile

- **WHEN** one or more montage profiles reference the channel profile
- **THEN** deletion is rejected with the number of references
- **AND** no montage or channel profile is removed.

### Requirement: Referenced channel profiles support version creation

The desktop SHALL allow an operator to create a new user profile from a locked
profile. The new profile SHALL have a new identity and editable signal fields;
the original profile and its montage references SHALL remain unchanged.

#### Scenario: Create a new version from a locked profile

- **WHEN** an operator chooses create new version
- **THEN** the draft starts with the locked profile's mapping and metadata
- **AND** saving creates a new profile identifier
- **AND** existing montages continue to reference the original profile.
