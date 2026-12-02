# analysis/live-analysis-execution Specification

## Purpose

Define the backend live-acquisition execution contract for the standalone `eeg-process-main` official algorithms (`cortical_hai`, `faa`, `meditation_feedback`, `brainbeat`, `fatigue_index`), including non-blocking scheduling, montage revision fencing, channel-isolated quality checks, and versioned live update payloads.

## ADDED Requirements

### Requirement: Execute standalone eeg-process algorithms in live acquisition without blocking capture

The backend live coordinator SHALL support independent live execution of `cortical_hai` (`30 s / 5 s`), `faa`, `meditation_feedback` (`4 s / 1 s`), `brainbeat_individualized` (`4 s / 1 s`), and `fatigue_index` (`4 s / 1 s`) on bounded non-blocking queues. Quality and NaN checks SHALL inspect only the resolved source channels required by each active algorithm.

#### Scenario: Live cortical_hai runs while F3/F4 are disconnected
- **WHEN** `cortical_hai` is active during acquisition and `F3`/`F4` contain `NaN` or high-amplitude noise while `Fz`, `Pz`, and `O1`/`O2` are valid
- **THEN** `cortical_hai` continues publishing valid `1/f` and `HAI` frames every `5 s` after `30 s` context accumulation
- **AND** raw acquisition and waveform streaming remain unblocked

### Requirement: Enforce montage revision fencing and explicit live IAPF lock provenance

Every live update for `cortical_hai`, `faa`, `meditation_feedback`, `brainbeat_individualized`, and `fatigue_index` SHALL carry `montage_revision`, `recording_elapsed_s`, `scientific_version`, `implementation_identity`, resolved source channels (including `is_virtual_oz`), and quality/warmup state. Montage switches SHALL reset stateful buffers and reject stale pre-revision results.

#### Scenario: Montage changes mid-session during live meditation_feedback
- **WHEN** the user switches the live montage and `montage_revision` increments
- **THEN** stateful `meditation_feedback`, `brainbeat`, `fatigue_index`, and shared live `iapf_lock` buffers reset cleanly
- **AND** any in-flight computation from the prior revision is rejected rather than published to the UI

### Requirement: Support live FAA event-period accumulation and 12s initial discard

When `faa` is active in live acquisition, the backend SHALL maintain a bounded `F3/F4` period buffer (capped at `1800 s`) aligned with preset events (`静息`, `冥想`, `评估`, `睁眼`), apply `1–50 Hz` + notch zero-phase filtering at period end, discard the initial `12.0 s` (`FAA_DISCARD_S`), and publish `compute_faa()` outputs (`faa`, `p_f3`, `p_f4`, `clean_epochs`, `total_epochs`, `clean_ratio`, `discard_s`, `analyzed_s`, `reason`).

#### Scenario: Preset period ends with valid F3/F4 data longer than 32s
- **WHEN** a live `冥想` period ends after `45 s` with valid `F3` and `F4` channels
- **THEN** the backend discards the first `12.0 s`, evaluates `compute_faa` on the remaining `33.0 s`
- **AND** publishes the exact `faa` scalar, `p_f3`/`p_f4` in `uV^2`, `clean_epochs/total_epochs`, and `analyzed_s = 33.0`

#### Scenario: Explicit period controls use sample acknowledgements
- **WHEN** WPF starts or finishes a period through `/api/live-recordings/sessions/{session_id}/faa-periods` and `/{period_id}/finish`
- **THEN** start returns 201, finish and `/{period_id}` GET return 200 with `faa-period-result-v1`, and DELETE cancellation returns 204
- **AND** boundaries are exclusive sample counters from acknowledged upload batches and finish retries keep the original boundary
- **AND** nested starts, conflicting finish boundaries and montage changes return 409, unknown sessions/periods return 404, and invalid ranges return 422 with structured errors

#### Scenario: A recording period encounters preview-only data
- **WHEN** a period with `source_scope=recording` encounters a batch uploaded with `recording=false`
- **THEN** the period is interrupted with `FAA_PERIOD_RECORDING_PAUSED` and no preview-only samples enter its report
- **AND** closing the owning card or session releases its buffers and fences late completion
