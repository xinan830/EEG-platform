## ADDED Requirements

### Requirement: Window lobe statistics
The system SHALL expose area-weighted bilateral DK lobe mean RMS and signed LI in review and export.

#### Scenario: Changing frames
- **WHEN** the user changes frames
- **THEN** statistics remain labelled as whole-window RMS

#### Scenario: Zero activity
- **WHEN** both means are zero
- **THEN** LI is unavailable
