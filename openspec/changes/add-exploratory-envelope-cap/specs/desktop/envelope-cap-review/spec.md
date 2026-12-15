# Spec Delta

## Purpose

Defines the Review panel presentation, parameter controls, navigation, stale-state protection, and lossless CSV export for exploratory band-limited EEG envelope co-activation patterns (`review.envelope_cap`).

## ADDED Requirements

### Requirement: Present exploratory envelope CAP results using explicit Analysis inputs
The Review panel SHALL bind exclusively to the selected recording, Analysis montage/reference snapshot, and preprocessing snapshot (never Viewer display montage), and SHALL provide controls for `band`, `interval`, `envelope_bin_ms`, `standardize_mode`, `frame_selection_mode`, `state_count` (`K=2..8`), and `random_seed`.

#### Scenario: Viewer montage switch does not alter Analysis envelope CAP inputs
- **WHEN** the user changes the waveform Viewer display montage without changing the Analysis reference/montage
- **THEN** the envelope CAP request continues to use the Analysis montage snapshot

### Requirement: Render absolute-time state ribbon, pattern maps, transitions, and diagnostics
The panel SHALL display an absolute-time state ribbon with gray unavailable gaps and click-to-seek navigation, each state's 2D head topomap (or explicit fallback channel-bar pattern when `topomap_available` is `false`), state summary table (`CAP 1..K`), self-inclusive transition probabilities, coverage ratio, candidate-K silhouette scores, and 5-seed ARI stability, plus an explicit non-clinical exploratory notice.

#### Scenario: Unavailable topomap degrades cleanly to channel-bar display
- **WHEN** the backend returns `topomap_available = false` due to sparse or unilateral electrode coverage
- **THEN** the panel displays the backend reason and renders per-channel envelope pattern bars without fabricating a head map

### Requirement: Prevent stale responses and stale exports across parameter or input changes
The Review ViewModel SHALL preserve pending `ForceRefresh`/`Debounce` intent on cancellation, ignore superseded late responses via revision guards, immediately mark prior data `IsStale` and disable CSV export while a refresh is pending or in flight, and export full `G17` IEEE-754 precision values plus complete `provenance_json` without desktop recomputation.

#### Scenario: Parameter change blocks stale export and rejects late prior response
- **WHEN** a slow CAP request is in flight and the user changes `band` or clicks refresh
- **THEN** `CanExport` becomes `false` immediately, the superseded response cannot overwrite the newer state, and CSV export re-enables only after the latest response applies

#### Scenario: Debounce and shared input cancellation immediately disable export
- **WHEN** a request parameter including random seed changes, a debounced refresh begins, or shared Analysis input invalidation cancels a request
- **THEN** existing data becomes stale before awaiting debounce/registration or running cancellation callbacks, and cancelled refreshes never re-enable export

#### Scenario: A backend response arrives despite cancellation
- **WHEN** a superseded request ignores cancellation and eventually returns, including after panel closure
- **THEN** it cannot apply its response, restore export, or discard a pending forced refresh for the current request
