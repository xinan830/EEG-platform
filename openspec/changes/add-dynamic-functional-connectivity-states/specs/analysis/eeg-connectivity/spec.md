# Spec Delta

## Purpose

Clarify connectivity artifact quality semantics, frequency reduction, and reproducible provenance for static and dynamic estimates.

## ADDED Requirements

### Requirement: Connectivity uses explicit artifact rejection policy
Static and dynamic connectivity SHALL reject amplitude epochs only through the configured preprocessing policy. All modes SHALL reject non-finite epochs. No implicit default amplitude threshold SHALL apply. `annotate` SHALL preserve annotations without rejecting epochs.

#### Scenario: No artifact rejection is selected
- **WHEN** `artifact_rejection.policy` is `none`
- **THEN** finite epochs are not removed by a hidden amplitude gate and the result reports that no artifact intervals were rejected

#### Scenario: Artifact rejection is selected
- **WHEN** `artifact_rejection.policy` is `reject` and the analyzed complete-epoch interval intersects a global or included-channel rejected interval
- **THEN** static connectivity returns `REJECTED_ARTIFACT_INTERVAL` and dynamic connectivity marks the window unavailable with the same stable reason

### Requirement: Honor rejected intervals in static connectivity
When the explicit artifact policy is `reject`, static connectivity SHALL return structured unavailability if its consumed complete-epoch interval overlaps a global rejected interval or an interval on an included channel. Dynamic connectivity SHALL mark overlapping windows unavailable with a stable reason.

#### Scenario: A rejected interval overlaps an analyzed window
- **WHEN** the policy is `reject` and a global or included-channel rejected interval overlaps the consumed samples
- **THEN** static connectivity returns `REJECTED_ARTIFACT_INTERVAL` and dynamic connectivity marks the window unavailable with that reason

### Requirement: Record effective connectivity preprocessing and quality controls
Static results SHALL report normalized preprocessing settings, effective filters, source SHA-256, algorithm version, clean-epoch minimum, finite-data rule, and artifact policy. Dynamic provenance SHALL identify the same quality semantics with its request and clustering settings.

#### Scenario: Reproduce a static connectivity result
- **WHEN** a static result is inspected outside its originating request
- **THEN** its provenance contains the normalized preprocessing configuration and the effective quality controls used by the result

### Requirement: Define connectivity frequency reduction
For each metric and clean epoch set, the estimator SHALL compute its metric estimate independently at each FFT frequency bin in the selected half-open band, then use the arithmetic mean of those bin estimates as the band matrix value. It SHALL NOT imply power weighting or frequency integration.

#### Scenario: Recompute a band matrix
- **WHEN** an independent implementation uses the same clean epochs and frequency bins
- **THEN** arithmetic averaging of the per-bin estimates reproduces the returned band matrix within numeric tolerance
