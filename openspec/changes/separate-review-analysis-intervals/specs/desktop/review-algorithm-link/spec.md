## ADDED Requirements

### Requirement: Validate both ends of an explicit link
Review SHALL validate the edited source and selected time-consuming targets against their own duration rules before applying an explicit interval. It SHALL preserve file-relative half-open sample coordinates and distinguish requested bounds from effective segments.

#### Scenario: Forty seconds from RBP
- **WHEN** the user applies [50,90) s from RBP to PSD, STFT and eligible analysis panels
- **THEN** each receives the same range without substituting a playback preset or moving the master cursor

#### Scenario: Unsupported interval
- **WHEN** an edited source or a selected target cannot use that duration
- **THEN** preview identifies the affected panel and reason before submitting incompatible work

### Requirement: Follow an explicit span
Continuous following SHALL retain the explicit sample count across cursor commits within recording bounds. Unlinking SHALL restore normal browsing.

#### Scenario: Move an explicit link
- **WHEN** an interior 40 s linked interval advances by 10 s
- **THEN** the next request covers exactly 40 s and an obsolete response cannot overwrite it
