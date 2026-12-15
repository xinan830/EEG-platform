## MODIFIED Requirements

### Requirement: Evaluate every sample-aligned amplitude window
Offline amplitude peak-to-peak quality control SHALL evaluate every complete sample-aligned window of its configured width, without skipping window origins. Strict clean-segment preparation SHALL evaluate peak-to-peak amplitude on the finite-run analysis-band signal contract used by ordinary artifact inspection, then apply the resulting per-channel rejected intervals to the original broadband samples before final analysis filtering. Muscle z-score detection SHALL retain the original broadband signal so high-frequency EMG energy is not attenuated. Manual rejected intervals SHALL be applied before automatic detection and filtering. The artifact detection identity SHALL change when these signal semantics change. The detector SHALL mark the per-channel union of windows whose finite-value peak-to-peak strictly exceeds the configured threshold, then apply the declared minimum duration and padding. Non-finite samples SHALL remain unavailable, channel masks SHALL remain independent, and intervals SHALL retain absolute half-open sample coordinates.

#### Scenario: Extrema straddle the former stride grid
- **WHEN** a valid half-second window exceeds 300 uV but neighboring 125 ms-spaced windows do not
- **THEN** the affected channel is still detected, regardless of its offset relative to that former grid

#### Scenario: Short or boundary windows
- **WHEN** a recording is shorter than the configured width or an exceeded window touches either recording edge
- **THEN** QC evaluates the available whole short recording or the complete edge-aligned window without fabricating outside samples

#### Scenario: Revise detection semantics
- **WHEN** the exact rolling detector or its amplitude input signal changes
- **THEN** revised QC identities invalidate reuse of older prepared signals, algorithm results and ICA confirmations, and inspection, preview and bounded gates continue to share the revised authoritative report

#### Scenario: Large slow baseline drift
- **WHEN** a recording contains slow baseline drift that exceeds the raw 0.5-second peak-to-peak threshold but is removed by the declared inspection high-pass, and no analysis-band artifact exceeds the threshold
- **THEN** strict clean-segment preparation SHALL retain the valid recording interval instead of rejecting the entire run

#### Scenario: Broadband muscle burst
- **WHEN** a finite-run broadband segment contains a muscle burst above the configured MNE z-score threshold
- **THEN** the burst SHALL still be detected using broadband samples, marked before final analysis filtering, and excluded from downstream clean-segment calculations

#### Scenario: Manual rejected interval
- **WHEN** a manual rejected interval overlaps a high-amplitude transient
- **THEN** the manual mask SHALL be applied before amplitude and muscle detection, and the transient SHALL not contaminate neighboring clean filtered samples
