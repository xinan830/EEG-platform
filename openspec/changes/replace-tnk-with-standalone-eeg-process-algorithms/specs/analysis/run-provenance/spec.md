# analysis/run-provenance Specification

## ADDED Requirements

### Requirement: Record shared scientific pipeline evidence for standalone algorithms

Standalone algorithm Runs SHALL preserve a typed `scientific_pipeline` provenance extension describing the ordered signal layout and unit, verified electrode roles, virtual-Oz derivation when used, shared platform preprocessing settings and scope, and algorithm-specific spectrum, fit, and integration ranges. The extension SHALL state that platform filtering is applied once and distinguish offline continuous preprocessing from live window-local preprocessing.

#### Scenario: Inspect standalone algorithm provenance

- **WHEN** a client retrieves a standalone algorithm result
- **THEN** its provenance identifies `shared-eeg-preprocessing-v1`, input `float64` samples-by-channels in volts, source channel order, role validation, shared 1–50 Hz band-pass and configured notch, and algorithm-specific spectral ranges
- **AND** it explicitly reports whether time-domain virtual Oz was synthesized and names its source channels when present
- **AND** the algorithm-specific ranges describe spectral reads/fits/integrals and do not imply another filter stage
