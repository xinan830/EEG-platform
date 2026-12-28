# Spec Delta: analysis/official-rbp-faa-brainbeat-execution

## MODIFIED Requirements

### Requirement: Execute FAA with explicit paired channels

The system SHALL execute official `faa` using verified `F3` and `F4` roles and the paired two-second Hann `rfft` epoch quality gate (±150 µV paired rejection, minimum 10 clean epochs, fixed `8–13 Hz` integration). Static and rolling execution default to `discard_s = 0.0`; period reports default to `12.0` s. Every scope SHALL report `duration_s`, `discard_s`, and `analyzed_s`.

#### Scenario: Static FAA result

- **WHEN** verified `F3` and `F4` source channels exist and meet the paired FAA quality contract after applying the configured `discard_s`
- **THEN** the Run returns FAA, F3/F4 alpha powers, epoch counts, clean ratio, `discard_s`, `analyzed_s`, actual range, and verified source-channel identities
- **AND THEN** it does not infer replacement channels when `F3` or `F4` is missing or fails formula validation

#### Scenario: Missing or unsuitable FAA source channels

- **WHEN** either `F3` or `F4` is missing, fails formula validation, both selections are identical, or the paired quality gate fails
- **THEN** the Run returns a structured failure or `null` FAA value with its paired-quality or role-validation reason
- **AND THEN** it does not infer a replacement channel or produce zero

### Requirement: Preserve the stateful BrainBeat boundary

The system SHALL expose `brainbeat_individualized` aligned 1:1 with `eeg-process-main` on `4 s` window / `1 s` step (`2 s` / `50%` Hann Welch, ±150 µV epoch amplitude gate, `Fz` theta `[max(4, iapf-6), iapf-2]` / `Pz` alpha `[iapf-2, iapf+2]` relative powers) and SHALL compute both the raw variant (`brainbeat`) and the per-channel `3–30 Hz` `specparam` aperiodic-subtracted residual variant (`brainbeat_flat`) with independent log-EMA smoothing (`alpha = 0.15`, `warmup = 3`). In live acquisition and sequential dynamic offline runs, log-EMA and IAPF-lock state SHALL advance deterministically in ascending sample order; offline static mode SHALL explicitly document single-window unsmoothed vs sequential-run behavior and SHALL NOT silently fabricate missing warmup state. Classic `brainbeat` (fixed 4–8 Hz / 8–12 Hz absolute power) SHALL remain distinct by `algorithm_id` and `scientific_version`.

#### Scenario: Initialize realtime state
- **WHEN** a realtime BrainBeat session starts
- **THEN** A stateful realtime path SHALL require its own session, IAPF-lock, EMA, quality, provenance and validation contract before enablement.

#### Scenario: Read BrainBeat in the catalog

- **WHEN** a client loads the official algorithm catalog
- **THEN** `brainbeat` and `brainbeat_individualized` (including `brainbeat_flat` output series) are available and runnable with distinct `scientific_version` and `implementation_identity`

#### Scenario: Offline windows do not inherit realtime state

- **WHEN** an offline `brainbeat_individualized` dynamic run is evaluated sequentially or via on-demand window replay
- **THEN** neither path inherits transient live acquisition buffers
- **AND** both paths use the same deterministic ascending-order IAPF-lock and log-EMA state transitions to return identical `brainbeat` and `brainbeat_flat` values for every window
