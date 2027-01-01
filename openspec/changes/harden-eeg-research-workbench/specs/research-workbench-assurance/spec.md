## ADDED Requirements
### Requirement: Lossless viewport transport
The raw sample endpoint SHALL preserve the same sample-major float64 volts, ordering, gaps and boundaries for JSON and binary requests.
#### Scenario: Desktop requests binary samples
- **WHEN** the desktop requests the versioned binary representation
- **THEN** it checks metadata and payload lengths before displaying the sample block
#### Scenario: Default read
- **WHEN** no binary representation is requested
- **THEN** JSON and its existing cell limit remain unchanged

### Requirement: Reproducible review
The workbench SHALL preserve sample identity, channel order and evidence across repeated analysis.
#### Scenario: Change session interval
- **WHEN** the operator changes a six-panel session interval
- **THEN** existing panels retain order and show the new interval or an explicit failure
#### Scenario: Review display changes
- **WHEN** the display rate changes
- **THEN** scientific inputs remain unchanged
### Requirement: Verifiable delivery
The release process SHALL distinguish missing evidence and unavailable assets from successful validation.
#### Scenario: Optional asset missing
- **WHEN** a required model is missing
- **THEN** readiness identifies the unavailable function
