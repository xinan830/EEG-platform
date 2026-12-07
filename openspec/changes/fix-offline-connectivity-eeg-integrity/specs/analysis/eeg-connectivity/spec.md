# EEG Connectivity

## Purpose

Provide electrode-level functional connectivity from explicit offline EEG windows while preserving signal identity, scientific timing, quality, and metric semantics.

## ADDED Requirements

### Requirement: Connectivity nodes represent validated electrode signals

With acquisition-montage provenance, the service MUST admit only original-reference signals without negative inputs or mean-reference signals with one positive and at least two negative inputs. It MUST exclude channel-reference and specified-pair formulas regardless of label.

#### Scenario: Exclude a bipolar derivation with an electrode-like label

- **WHEN** a channel named `Fz-AVG` has a `channel` or `specifiedpair` formula
- **THEN** it is excluded from the connectivity matrix
- **AND** it is identified in the response's excluded-channel facts

#### Scenario: Include a valid average-referenced electrode

- **WHEN** a channel has a validated `mean` formula with one positive electrode
- **THEN** it is admitted as that electrode's node, subject to quality and coordinate eligibility

### Requirement: Connectivity preserves unknown formula and spatial identity

Without formula provenance, the service MAY use the canonical channel inventory and non-cortical exclusions, but MUST report formula identity as unavailable. Missing or ambiguous coordinates MUST remain spatially unavailable.

#### Scenario: Preserve legacy fallback provenance

- **WHEN** a recording has no channel formula provenance
- **THEN** the service uses the canonical channel inventory and reports formula identity as unavailable

#### Scenario: Do not invent missing electrode coordinates

- **WHEN** an eligible channel has missing or ambiguous coordinates
- **THEN** its spatial location remains unavailable

### Requirement: Connectivity reports the samples actually analyzed

The API MUST interpret request start as file-absolute seconds, floor the start to a sample index, and use only complete analysis epochs. The returned actual interval MUST end at the last sample consumed by a complete epoch, not at the requested or recording-slice end. A result MUST meet the declared minimum of five clean epochs; otherwise it MUST return structured unavailability.

#### Scenario: Ignore an incomplete trailing epoch in reported coverage

- **WHEN** a window ends with samples that do not complete a five-second epoch
- **THEN** the reported actual end is the end of the last complete epoch

#### Scenario: Reject a Delta window below its quality minimum

- **WHEN** the selected Delta band cannot provide five clean epochs
- **THEN** the API reports a structured insufficient-window result and no matrix or edges

### Requirement: Connectivity metric and band semantics are independently verifiable

The wPLI implementation MUST use debiased squared wPLI. Coherence MUST use magnitude-squared coherence and identify it as such in the response. PLV MUST use the magnitude of the mean unit-phase difference. Each metric MUST preserve its frequency reduction and clean-epoch handling. Independent tests MUST verify each metric against a reference calculation.

#### Scenario: Adjacent bands assign their shared edge once

- **WHEN** a frequency bin lies exactly at a shared band boundary
- **THEN** the higher-frequency band owns the bin under the declared half-open edge convention

#### Scenario: Compare a metric to an independent reference

- **WHEN** a deterministic multichannel signal is evaluated by each supported metric
- **THEN** production output matches an independently expressed reference within its declared numeric tolerance

### Requirement: Connectivity uses explicit frequency-band boundaries

Frequency intervals MUST use the half-open convention `[low, high)`. Display thresholding MUST NOT be described as statistical significance.

#### Scenario: Adjacent bands assign their shared edge once
- **WHEN** a frequency bin lies exactly at a shared band boundary
- **THEN** the higher-frequency band owns the bin

#### Scenario: Display threshold is not statistical significance
- **WHEN** the user applies a display threshold to connectivity edges
- **THEN** the response and UI describe it as a display filter rather than statistical significance
