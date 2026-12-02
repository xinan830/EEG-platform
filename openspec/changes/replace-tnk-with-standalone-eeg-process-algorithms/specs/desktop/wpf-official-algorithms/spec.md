# Spec Delta: desktop/wpf-official-algorithms

## REMOVED Requirements

### Requirement: Preserve TNK on-demand chart history for the active session
**Reason**: The `tnk_biofeedback` group and all TNK workbench/review panels are retired and removed in favor of standalone `eeg-process-main` official modules (`cortical_hai`, `faa`, `meditation_feedback`, `brainbeat_individualized`, `fatigue_index`).
**Migration**: Each standalone module uses the standard official dynamic/live chart lifecycle without TNK-specific workbench sessions.

### Requirement: Keep the Review TNK chart bounded by published results
**Reason**: The Review TNK panel and TNK chart projection are removed alongside `tnk_biofeedback`.
**Migration**: Standalone official Review cards bind directly to their respective official dynamic/on-demand result streams.

## ADDED Requirements

### Requirement: Present standalone eeg-process-main algorithms across Catalog, Review, and Live Acquisition

The WPF client SHALL remove all TNK views, ViewModels, and catalog entries, and SHALL provide standalone Algorithm Detail, Recording Review, and Live Acquisition cards for `cortical_hai`, `faa`, `meditation_feedback`, `brainbeat_individualized` (raw + `brainbeat_flat`), and `fatigue_index`. Cards SHALL render read-only role/virtual-`Oz` badges, backend values, units, quality/warmup states, and SciChart plots with zero client-side DSP.

#### Scenario: Cortical/HAI card renders 1/f and HAI in one coordinated view
- **WHEN** `cortical_hai` results are displayed in Algorithm Detail, Recording Review, or Live Acquisition
- **THEN** one unified card displays `1/f` (`Fz`, `Pz`, `Oz`, `Pz+Oz`) and `HAI` (`Fz`, `Pz`, `Oz`) curves and current values with read-only ROI badges and zero channel-override dropdowns

#### Scenario: Meditation Feedback card renders composite and three sub-scores
- **WHEN** `meditation_feedback` results are displayed in Algorithm Detail, Recording Review, or Live Acquisition
- **THEN** one unified card displays `综合冥想分` (`0–100`) alongside `放松度`, `空间分布`, and `节律稳定性` curves and explicit degradation/warmup status from backend provenance

#### Scenario: FAA, BrainBeat, and Fatigue cards reflect backend provenance and quality
- **WHEN** `faa`, `brainbeat_individualized` (raw + flat), or `fatigue_index` results are displayed
- **THEN** each card renders only backend-returned values, units, warmup/gate-failure reasons, and read-only role badges (`F3/F4` for FAA; `Fz/Pz` for BrainBeat; `Fz/Pz/Oz` for Fatigue)

### Requirement: Handle historical TNK Runs gracefully as retired unavailable

When opening a workspace or Run history that contains persisted `tnk_biofeedback` or `tnk_*` Runs, the WPF client SHALL NOT crash or attempt to execute or re-render TNK workbench views, and SHALL display a clear retired/unavailable status without fabricating values.

#### Scenario: Historical tnk_biofeedback Run is inspected in Run history
- **WHEN** the user inspects a persisted historical Run whose `algorithm_id` is `tnk_biofeedback`
- **THEN** the UI shows that the TNK metric group has been retired and is unavailable for playback or recomputation
- **AND** raw recording and other official algorithm Runs remain unaffected
