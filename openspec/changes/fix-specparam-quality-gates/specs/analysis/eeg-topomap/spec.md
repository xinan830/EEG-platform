# Spec Delta

## ADDED Requirements

### Requirement: Specparam exponent maps require authoritative and distributed scalp positions
Specparam exponent maps SHALL use only channels with authoritative EEG identity and a valid, unique scalp coordinate. A map SHALL be unavailable when eligible channels are spatially clustered, approximately collinear, duplicated, or do not provide the declared minimum spatial coverage. Channels with invalid fit quality SHALL be excluded from interpolation, and the unavailable reason SHALL state the failed spatial or quality gate.

#### Scenario: Four frontal electrodes do not cover the scalp
- **WHEN** four or more eligible channels occupy only the frontal region
- **THEN** the Specparam map is unavailable with a coverage reason and does not render a whole-scalp interpolation

#### Scenario: Duplicate or collinear positions
- **WHEN** eligible channels have duplicate coordinates or insufficient two-dimensional coverage
- **THEN** the map is unavailable and identifies the spatial coverage failure

#### Scenario: Invalid exponent fit
- **WHEN** a channel has unsuccessful or invalid exponent quality
- **THEN** that channel is excluded from the map and is not assigned an interpolated value
