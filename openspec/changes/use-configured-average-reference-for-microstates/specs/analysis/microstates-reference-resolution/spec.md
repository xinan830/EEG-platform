## ADDED Requirements

### Requirement: Resolve the microstates reference independently from display montage
The system SHALL inspect the verified recording channel/montage snapshot before microstates computation. When the snapshot declares an average reference group with at least two valid physical EEG inputs, microstates SHALL construct its analysis signal from the physical inputs and subtract the sample-wise mean of that group. The WPF display montage selection SHALL remain unchanged.

#### Scenario: Display uses REF and configuration declares average reference
- **WHEN** WPF selects a `REF` display montage and the verified channel configuration declares an average group
- **THEN** microstates SHALL use the configured group for its analysis reference
- **AND** WPF SHALL continue displaying the selected `REF` montage
- **AND** provenance SHALL identify the configured group and its source snapshot

#### Scenario: No configured average reference
- **WHEN** no valid average reference group is declared
- **THEN** microstates SHALL apply its internal CAR to valid cortical EEG channels
- **AND** provenance SHALL identify the algorithm fallback

#### Scenario: Invalid configured group
- **WHEN** a declared group has fewer than two usable inputs, missing physical channels, duplicate labels, or mixed reference formulas
- **THEN** the service SHALL return a structured unavailable result
- **AND** it SHALL not silently substitute another reference scheme

#### Scenario: Mean labels are also used by a non-CAR montage
- **WHEN** a catalogue entry declares `AverageReferenceLabels` but its output formulas use a paired or channel reference
- **THEN** that entry SHALL NOT count as a configured average-reference group
- **AND** microstates SHALL resolve only groups whose saved output formulas consistently use the declared mean

### Requirement: Preserve reproducibility
The effective reference source, normalized channel group, display montage identity and source snapshot identity SHALL participate in the microstates cache key and result provenance.

#### Scenario: Reference configuration changes
- **WHEN** the configured average group or selected display montage changes
- **THEN** a previous microstates result SHALL not be reused
