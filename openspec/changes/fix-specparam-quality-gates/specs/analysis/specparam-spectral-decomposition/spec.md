# Spec Delta

## Purpose

Defines reliable channel selection, artifact handling, parameter-quality reporting, and provenance for offline periodic and aperiodic EEG spectral decomposition.

## ADDED Requirements

### Requirement: Select only EEG analysis channels using channel identity metadata
Specparam analysis SHALL use confirmed EEG channels from the recording's authoritative channel-role metadata. Auxiliary, reference, ground, and unconfirmed channels SHALL NOT be silently treated as cortical EEG. If no eligible EEG channel remains, the service SHALL return a structured unavailable result.

#### Scenario: Recording contains only reference channels
- **WHEN** a Specparam request targets a recording with no confirmed EEG channels
- **THEN** the service returns `INSUFFICIENT_CORTICAL_CHANNELS` and emits no fitted channel or topomap values

#### Scenario: Auxiliary labels are not canonical or have suffixes
- **WHEN** a recording contains channels such as `EOG1`, `ECG-A`, or `EMG Chin` without confirmed EEG identity
- **THEN** those channels are excluded based on channel identity metadata and are listed as excluded

### Requirement: Apply channel-scoped artifact intervals only to participating EEG data
Specparam SHALL honor the configured artifact policy and each interval's channel scope. An `annotate` interval SHALL be reported without rejecting Welch windows. Under `reject`, a channel-specific interval SHALL affect a shared Welch segment only when its channel intersects the selected EEG inputs; global intervals SHALL affect all selected inputs.

#### Scenario: Annotated interval preserves Welch windows
- **WHEN** artifact policy is `annotate` and an interval overlaps the requested window
- **THEN** the interval is recorded in provenance and the same Welch windows remain eligible as without that annotation

#### Scenario: Rejected interval belongs only to an excluded channel
- **WHEN** artifact policy is `reject` and a channel-scoped interval names only an excluded auxiliary channel
- **THEN** selected EEG Welch counts and fitted values are unchanged from a request without that interval

### Requirement: Report independent aperiodic and periodic result quality
Each channel SHALL expose explicit fit success and quality states. Failed or non-finite channel fits SHALL have quality `invalid`. A periodic peak limitation SHALL be represented at peak-level or as a periodic-quality flag and SHALL NOT by itself invalidate a valid aperiodic exponent.

#### Scenario: Flat channel cannot produce an exponent
- **WHEN** a selected EEG channel has a flat or zero spectrum
- **THEN** its fit is unsuccessful, its quality is `invalid`, and its exponent is unavailable

#### Scenario: Peak width reaches a fitting boundary
- **WHEN** a periodic peak reaches a configured width boundary while the aperiodic fit remains valid
- **THEN** the peak receives a width-boundary quality flag and the channel's aperiodic quality remains independently available

### Requirement: Preserve noise and oscillation evidence without overstating peak certainty
Specparam peak output SHALL identify fitted periodic components as candidates. Peak detection settings and current quality flags SHALL be included in provenance and the response. Deterministic regression tests SHALL bound candidate-peak counts on a multi-seed aperiodic-noise fixture and verify recovery of injected oscillations without changing the underlying fit parameters.

#### Scenario: Pure aperiodic synthetic signal
- **WHEN** a deterministic suite analyzes multiple seeds of a signal without injected oscillations
- **THEN** its documented aggregate peak-count bound is enforced and peaks are labeled as candidates

#### Scenario: Signal contains known oscillations
- **WHEN** a deterministic signal contains known oscillation centers
- **THEN** fitted candidate peaks recover those centers within the test tolerance and preserve their peak-level quality information

### Requirement: Version current result semantics and record effective analysis inputs
Every Specparam result SHALL report the current algorithm version, selected channel order, requested and actual time range, requested and effective fit frequencies, filter and notch settings, artifact policy and interval counts, Specparam library version, and fit settings.

#### Scenario: Non-bin-aligned frequency boundaries
- **WHEN** requested fit limits do not align with Welch frequency bins
- **THEN** the result reports the actual first and last fitted frequency bins and preserves requested limits in provenance
