## ADDED Requirements

### Requirement: Exact spectral requests are independent of playback presets
The service SHALL resolve explicit PSD, RBP and STFT requests into one exact sample interval, separate from ordinary step-aligned requests. Channel order, physical units, internal segmentation, quality gates and preprocessing provenance SHALL follow the same scientific executor.

#### Scenario: Custom durations
- **WHEN** a valid interval spans 15 s, 40 s or a non-integer number of seconds
- **THEN** the response covers the requested sample boundaries without step rounding, shortening or warm-up substitution

#### Scenario: Invalid input
- **WHEN** a request specifies unsupported exact mode, mismatched endpoint, insufficient duration or bounds outside the recording
- **THEN** the service rejects the request with a diagnosable error before computing

#### Scenario: Compatible browsing
- **WHEN** a client omits exact selection
- **THEN** the original dynamic window and step options still apply and exact and sliding results cannot be confused on reuse or recovery
