# analysis/eeg-process-standalone-algorithms Specification

## Purpose

Define the shared formula-aware electrode role resolution, Scheme A virtual `Oz` synthesis, channel-isolated quality gates, deterministic IAPF-lock/stateful replay semantics, and standalone 1:1 replicated `eeg-process-main` official algorithms (`cortical_hai`, `meditation_feedback`, `fatigue_index`).

## ADDED Requirements

### Requirement: Apply shared scientific preprocessing in the declared order

Standalone modules SHALL consume `float64` signals in volts after formula-verified role resolution, optional virtual-Oz synthesis, and shared platform filtering. They SHALL NOT repeat platform filtering.

#### Scenario: Run algorithms with different spectral ranges from shared input

- **WHEN** newly integrated modules such as RBP, cortical HAI, FAA, meditation feedback, individualized BrainBeat, and fatigue index consume the same verified analysis-channel snapshot
- **THEN** each uses the shared platform preprocessing result
- **AND** each applies only its declared spectral range and metric formula after preprocessing
- **AND** provenance reports shared preprocessing and the algorithm's own spectral or fitting ranges
- **AND** provenance identifies the shared contract as `shared-eeg-preprocessing-v1` and states `applied_once = true`

### Requirement: Record scientific pipeline provenance

Each standalone result SHALL include a `scientific_pipeline` extension conforming to `docs/algorithms/standalone-eeg-processing-contract.md`.

#### Scenario: Inspect pipeline evidence

- **WHEN** a client retrieves a standalone algorithm result
- **THEN** provenance records channel order, role validation, virtual-Oz source, shared filter scope and phase, and algorithm-specific read, fit, or integration ranges

### Requirement: Preserve the published IAPF scientific contract

This change SHALL preserve the existing IAPF scientific core and output contract. A preprocessing change that alters its output requires a separately versioned change and updated implementation identity, cache identity, and frozen evidence.

#### Scenario: Refactor shared role resolution for IAPF

- **WHEN** IAPF adopts extracted shared role-resolution code
- **THEN** its published output and provenance remain unchanged
- **AND** a change that alters them is versioned and validated separately

#### Scenario: Virtual Oz is synthesized before shared preprocessing

- **WHEN** a module requires `Oz` and the recording provides verified referential `O1` and `O2` but no valid physical `Oz`
- **THEN** the system forms time-domain `Oz(t) = (O1(t) + O2(t)) / 2` before the shared band-pass and notch
- **AND** it does not independently filter the sources before averaging or average their PSDs

### Requirement: Resolve electrode roles by verified formula with Scheme A virtual Oz

Standalone `eeg-process-main` modules SHALL resolve roles (`Fz`, `Pz`, `Oz`, `O1`, `O2`, `F3`, `F4`) via formula-aware validation, rejecting bipolar or mismatched-reference formulas. When physical `Oz` is absent for an `Oz`-requiring module, the backend SHALL synthesize time-domain `Oz = (O1 + O2) / 2` before shared preprocessing/PSD and record virtual provenance. Unused channels SHALL NOT trigger quality-gate rejection.

#### Scenario: Physical Oz absent with valid O1 and O2
- **WHEN** a recording or live montage lacks physical `Oz` but provides verified referential `O1` and `O2`
- **THEN** the backend synthesizes time-domain virtual `Oz = (O1 + O2) / 2` before shared filtering and PSD calculation
- **AND** provenance explicitly records `is_virtual_oz = true`, `oz_source = "virtual_o1_o2_mean"`, and the exact `source_channels`

#### Scenario: Misnamed or bipolar channel formula
- **WHEN** a channel named `Pz-REF` or `F3-REF` actually carries a bipolar formula such as `Cz - Pz` or `F3 - F4`
- **THEN** formula-aware role validation rejects it for that role
- **AND** the algorithm returns a structured unavailable or role-missing failure without fabricating values

#### Scenario: Unused channel contains NaN
- **WHEN** an unused channel contains `NaN` samples while all required role channels are finite and clean
- **THEN** the algorithm executes normally and does not fail its quality gate due to the unused channel

### Requirement: Execute standalone cortical_hai (1/f + HAI) on shared 30s/5s Welch PSD

The system SHALL provide `cortical_hai` on `30 s` window / `5 s` step (`4 s` Hann Welch, `50%` overlap, ±150 µV + `>= 75%` clean-ratio gate). It SHALL output unsmoothed `3–30 Hz` `specparam` aperiodic exponent/offset for `Fz`, `Pz`, `Oz` (or virtual `Oz`), and pooled `Pz+Oz`, alongside raw-PSD `HAI = log10(P[13, 25] / P[1, 8])` for `Fz`, `Pz`, and `Oz`. IAPF peak-selection failure SHALL NOT suppress valid `1/f` or `HAI` outputs.

#### Scenario: Valid 30s window produces 1/f and HAI together
- **WHEN** a `30 s` window passes the `>= 75%` clean-ratio gate with `Fz`, `Pz`, and `Oz` (or virtual `Oz`) available
- **THEN** `cortical_hai` returns `1/f` exponent and offset for `Fz`, `Pz`, `Oz`, and `Pz+Oz` alongside `HAI` (`log10_ratio`) for `Fz`, `Pz`, and `Oz`
- **AND** both metric families share the exact same window bounds, preprocessing provenance, and Welch PSDs

#### Scenario: Window fails clean-ratio gate
- **WHEN** clean signal ratio in a `cortical_hai` window is below `0.75`
- **THEN** the window returns `gate_failed` with structured reason `low_quality` and `null`/`NaN` outputs without fabricating or carrying over prior values

### Requirement: Execute standalone meditation_feedback as one unified module

The system SHALL provide `meditation_feedback` on `4 s` window / `1 s` step (`2 s` / `50%` Hann Welch, IAPF-dependent) over `Fz`, `Pz`, and `Oz` (or virtual `Oz`). It SHALL output four `0–100` scores: `relaxation`, `spatial_distribution` (with `sd_valid = posterior_alpha_ratio >= 0.02`), `rhythm_stability` (10-frame history, 8-frame warmup, `1/(1+CV)`, weighted `0.2/0.4/0.4`), and `composite_meditation` (`0.8*stability + 0.2*spatial` with explicit degraded weights).

#### Scenario: Meditation feedback during stability warmup
- **WHEN** fewer than `8` clean frames have accumulated in the per-channel stability history
- **THEN** `rhythm_stability` uses neutral `0.65` (`50.0` score) with `stability_ready = false`
- **AND** `composite_meditation` records `quality = "degraded"` (or `"partial"`) and publishes explicit component weights

#### Scenario: Low posterior alpha triggers spatial floor gate
- **WHEN** `posterior_alpha_ratio < 0.02` while `stability_ready = true`
- **THEN** `sd_valid` is `false` and `composite_meditation` falls back explicitly to `weights = {"stability": 1.0, "spatial_distribution": 0.0}` with degraded quality provenance

### Requirement: Execute standalone fatigue_index with per-channel log-EMA

The system SHALL provide `fatigue_index` on `4 s` window / `1 s` step (`2 s` / `50%` Hann Welch) across `Fz`, `Pz`, and `Oz` (or virtual `Oz`) using `theta = [max(4.0, iapf - 6.0), iapf - 2.0]` and `beta = [iapf + 2.0, 30.0]`. Each channel SHALL maintain an independent log-EMA (`warmup_count = 3`, `alpha = 0.15`) returning `exp(log_ema)` (`ratio`), reporting `null`/`NaN` with explicit state during warmup or invalid power.

#### Scenario: Fatigue index completes 3-frame warmup
- **WHEN** a channel accumulates `3` valid `theta/beta` frames in ascending order
- **THEN** frames `1` and `2` report `insufficient_data` (`warmup`) and frame `3` publishes `exp(mean(log_ratios[0:3]))` as `ready`

### Requirement: Deterministic IAPF lock and stateful replay contract

For IAPF-dependent modules (`meditation_feedback`, `brainbeat_individualized`, `fatigue_index`), live acquisition SHALL lock `iapf_global` via median of `3` qualified `30 s / 5 s` IAPF windows (`10.0 Hz` fallback until locked with explicit provenance). In offline dynamic mode, full-run and on-demand replay SHALL advance stateful history and EMA deterministically in ascending sample order so seek order never alters results.

#### Scenario: Seeking backwards in offline Review
- **WHEN** the user seeks to an earlier window `t` during on-demand offline review of `meditation_feedback` or `fatigue_index`
- **THEN** the backend evaluates or replays from the nearest valid earlier checkpoint in ascending sample order
- **AND** returns the exact same numerical value and warmup/quality state as a sequential full-run evaluation at window `t`
