# Spec Delta

## Purpose

Defines the independent Review panel (`review.gaussian_hmm`), controls, convergence/scope indicators, dual transition views, stale-state protection, and lossless CSV export for observation-space EEG Gaussian-HMM analysis.

## ADDED Requirements

### Requirement: Provide an independent Gaussian-HMM Review panel distinct from CAP and dynamic connectivity
The Review workspace SHALL host Gaussian-HMM in its own independent panel (`review.gaussian_hmm`), binding exclusively to the selected recording, Analysis montage/reference snapshot, and preprocessing snapshot, and providing controls for `band`, `interval`, `envelope_bin_ms`, `standardize_mode`, `state_count`, `covariance_type`, and `random_seed`.

#### Scenario: Gaussian-HMM panel remains separate from CAP and dynamic connectivity
- **WHEN** the user opens `review.gaussian_hmm`
- **THEN** it uses its own endpoint, ViewModel, and provenance, and clearly indicates `观测空间 Gaussian-HMM（非 TDE-HMM / DyNeMo）`

### Requirement: Display convergence diagnostics, Viterbi sequence ribbon, emission maps, and dual transitions
The panel SHALL display convergence status (`converged_restart_count / restart_count`, `n_iter_used`, `log_likelihood`, `AIC`, `BIC`, `ARI`), an absolute-time Viterbi state ribbon with gray unavailable gaps and click-to-seek, state emission pattern topomaps (or fallback channel bars when `topomap_available = false`), and side-by-side learned Markov `transmat_` vs empirical gap-safe Viterbi transition probabilities.

#### Scenario: Convergence failure displays structured backend reason without stale state
- **WHEN** the backend returns `HMM_DID_NOT_CONVERGE` or `INSUFFICIENT_OBSERVATIONS_FOR_COVARIANCE`
- **THEN** the panel clears stale results, displays the structured error reason, and keeps CSV export disabled

### Requirement: Prevent stale responses and stale exports across parameter or input changes
The Review ViewModel SHALL preserve pending `ForceRefresh`/`Debounce` intent on cancellation, ignore superseded late responses via revision guards, immediately mark prior data `IsStale` and disable CSV export while a refresh is pending or in flight, and export full `G17` IEEE-754 precision values plus complete `provenance_json` without desktop recomputation.

#### Scenario: Parameter change blocks stale export and rejects late prior response
- **WHEN** a slow HMM request is in flight and the user changes `covariance_type` or `state_count`
- **THEN** `CanExport` becomes `false` immediately, the superseded response cannot overwrite the newer state, and CSV export re-enables only after the latest response applies

#### Scenario: Idle results become stale before debounce or registration
- **WHEN** any request parameter, including `random_seed`, or a shared scientific input changes while results are visible
- **THEN** export is disabled synchronously before any await; canceled debounce does not restore export, while exact unchanged requests may reuse verified current data

#### Scenario: A backend response ignores cancellation and arrives late
- **WHEN** a superseded response is delivered despite its canceled request token, including after panel closure
- **THEN** token/revision/closure checks prevent it from changing displayed data or enabling export

#### Scenario: Excluded-channel emissions remain unavailable in rendering and export
- **WHEN** an emission mean or marginal variance is null because a constant channel was excluded from fitting
- **THEN** C# preserves null during deserialization, channel bars show an unavailable label, and CSV emits an empty field with the exclusion reason recoverable from provenance
