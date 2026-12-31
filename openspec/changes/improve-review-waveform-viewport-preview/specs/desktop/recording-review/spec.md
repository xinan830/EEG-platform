## ADDED Requirements

### Requirement: Pending waveform drags yield to the latest navigation target
The review workspace SHALL discard queued viewport reads superseded by a newer pointer target, track click, or completed selection. It SHALL publish the exact final target without binding data from an older request to the new viewport.

#### Scenario: A queued cold drag is followed by a cached target
- **WHEN** a pending drag location is outside the waveform cache and the user returns to an already loaded range before the queued request begins
- **THEN** the cached target is applied immediately
- **AND** the superseded location causes no additional window read or view publication

#### Scenario: Move to a distant position
- **WHEN** the user deliberately jumps to a distant position with a detail time scale
- **THEN** the chart loads the bounded window for that target and keeps the same recorded time for cursor and event navigation
