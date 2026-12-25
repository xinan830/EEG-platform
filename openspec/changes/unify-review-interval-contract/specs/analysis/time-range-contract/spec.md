# Spec Delta

## ADDED Requirements

### Requirement: Explicit review intervals preserve recording sample identity

Review SHALL resolve an explicit linked interval once on the recording's absolute half-open sample grid (floor start, nearest even end) and preserve it across linkable panels with the current preprocessing and ordered channel binding. Panel constraints SHALL reject invalid intervals without substitution. Existing units, quality gates and provenance SHALL be preserved.

#### Scenario: Decimal limit at a nonzero offset
- **WHEN** a 1000 Hz recording supplies [4.001,64.001) s to source localization
- **THEN** the duration check accepts 60000 samples but rejects one more sample

#### Scenario: Insufficient or out-of-recording request
- **WHEN** the explicit interval exceeds the recording or fails a panel's minimum
- **THEN** that panel reports the error without substituting another interval or stale result

### Requirement: Separate requested coverage from complete analysis segments

Review SHALL distinguish the requested range from the actual complete-segment extent when they differ, without labeling rejected gaps as usable duration. Re-linking SHALL preserve the requested interval.

#### Scenario: Incomplete final epoch
- **WHEN** Alpha connectivity with complete 2 s epochs analyzes [50,91) s
- **THEN** the user can distinguish [50,90) s coverage and the unused 1 s tail, and a new link requests [50,91) s
