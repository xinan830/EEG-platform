## ADDED Requirements

### Requirement: Whole-record waveform preview uses bounded storage and reads
The desktop SHALL make the waveform across the full recording available as a cancellable display preview. It SHALL prepare missing preview data from bounded source chunks and reuse complete cached display data for the matching recording and display source.

#### Scenario: Preview an uncached long recording
- **WHEN** the user opens the whole-record waveform preview without a matching cached overview
- **THEN** the preview reports preparation and does not allocate the entire raw waveform as a single window
- **AND** a completed preview preserves extrema, gaps, channel order, and recording-second coordinates

#### Scenario: Reopen a completed overview
- **WHEN** the user opens a whole-record preview with a valid matching cache
- **THEN** the preview displays the cached extrema without reading the whole raw recording again
