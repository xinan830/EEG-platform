## ADDED Requirements

### Requirement: Review offers a fixed waveform display sampling rate
The desktop SHALL offer the recording sampling rate by default and lower selectable display rates. A selected rate SHALL define the plotted sample grid across zoom, seek, and playback. Downsampling SHALL apply anti-alias filtering and preserve the recording time origin and unavailable intervals.

#### Scenario: Switch between 1000 Hz and 250 Hz
- **WHEN** the user selects 250 Hz for a 1000 Hz recording and zooms in
- **THEN** the ordinary waveform and sample markers use the same 4 ms grid
- **AND** selecting the original rate again restores the 1 ms grid
- **AND** the recording, cursor, event times, and scientific input retain their original sample and time contracts

#### Scenario: Read overlapping windows or encounter a gap
- **WHEN** the same recorded time is viewed in overlapping windows or the source contains unavailable samples
- **THEN** the same target samples have the same phase and values across windows
- **AND** the display breaks at unavailable intervals

#### Scenario: Revisit a cached window at the same rate
- **WHEN** the user returns to a cached time range with matching display rate, filter and montage
- **THEN** the displayed frame is reused without another source read for that window

#### Scenario: Read the selected display rate
- **WHEN** the user opens the rate list or selects 125 Hz
- **THEN** the list and the closed control present the configured labels, such as `125 Hz`
