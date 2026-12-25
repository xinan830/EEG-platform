## Purpose
Use verified recording montage formulas to distinguish shared references from bipolar derivations in review.
## ADDED Requirements
### Requirement: Verified shared reference
Review SHALL derive electrode roles from the complete verified common reference, retain output order and respect algorithm-specific eligibility.
#### Scenario: Common negative
- **WHEN** each distinct positive shares the same separate reference
- **THEN** eligible analyses use the physical positive for role and template matching and retain the measured channel identity
#### Scenario: Mixed montage
- **WHEN** unrelated bipolar pairs or ambiguous outputs are presented
- **THEN** a matching suffix alone MUST NOT qualify them as a common reference
#### Scenario: Missing template site or quality rejection
- **WHEN** the template lacks a required electrode or a window fails quality checks
- **THEN** review identifies the limitation without inventing an electrode or shifting the requested window
#### Scenario: Reject mixed groups before network processing
- **WHEN** a registered montage mixes hardware and mean references, repeats a positive, or uses incompatible pools or weights
- **THEN** static and dynamic connectivity, CAP and Gaussian-HMM SHALL reject the complete input with a structured reference error even if individually valid outputs remain
#### Scenario: Reference mismatch outside the selected channels
- **WHEN** a registered output outside the requested subset contradicts the common reference or cannot be bound to its formula
- **THEN** microstates and template source localization SHALL reject the inconsistent snapshot, preserving each algorithm's allowed reference types
#### Scenario: Map failure and recovery
- **WHEN** a numeric window succeeds but the selected topomap is unavailable
- **THEN** review SHALL show the projection reason and withhold the link until a valid view is selected, preserving the numeric result and any independent window failure
