# Spec Delta

## MODIFIED Requirements

### Requirement: Preserve source channel order

The system SHALL preserve the order and raw labels reported by the source file
and SHALL offer those raw labels as algorithm input choices. It SHALL NOT infer
physiological identity from names or source order, or apply an unbound global
mapping. Physiological identities SHALL come only from an explicit recording-
bound device-profile snapshot, source metadata, or explicit recording-level
confirmation.

#### Scenario: Analyze an imported O2 channel

- **WHEN** an imported recording exposes raw label `O2` and a user selects it
  for an algorithm
- **THEN** the Run records and returns `O2` as its source channel
- **AND THEN** no semantic `Oz` assignment is created

#### Scenario: List imported channels

- **WHEN** recording metadata is returned
- **THEN** channel labels appear in source-file order

#### Scenario: Preserve explicit physiological identities

- **WHEN** a recording has an explicit, source-matched identity snapshot
- **THEN** the system exposes those identities aligned with the unchanged raw channel order
- **AND** it does not infer a different role from the channel label or position

#### Scenario: No identity snapshot is available

- **WHEN** an imported source has no identity metadata or explicit user confirmation
- **THEN** its physiological identity remains unconfirmed while waveform reading and raw-label selection remain available
