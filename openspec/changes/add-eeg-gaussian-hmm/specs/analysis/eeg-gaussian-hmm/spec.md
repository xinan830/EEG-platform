# Spec Delta

## Purpose

Defines reproducible, observation-space multi-channel Gaussian Hidden Markov Model (Gaussian-HMM) analysis over frozen band-limited EEG envelope sequences, enforcing contiguous-run sequence segmentation, identifiability and convergence gates, permutation-invariant labeling, and complete provenance.

## ADDED Requirements

### Requirement: Reuse frozen envelope features and segment HMM sequences strictly at clean-run boundaries
The backend SHALL reuse the frozen `envelope_features.py` (`contiguous_clean_segments`, edge-trimmed Hilbert envelopes, integer-sample `envelope_bin_ms` grid) and SHALL pass valid bins to the HMM strictly as independent contiguous run sequences (`lengths = [len(run_1), ...]`) so Markov transitions reset at every bad-segment or edge-trim gap; runs shorter than `min_run_bins` (default `max(5, state_count)`) SHALL be marked unavailable with `RUN_TOO_SHORT_FOR_HMM`.

#### Scenario: Bad-segment gaps reset sequence transitions without bridging
- **WHEN** valid envelope bins are separated by a rejected artifact interval or edge-trimmed boundary
- **THEN** the HMM fits and decodes each contiguous clean run via `lengths`, never treating bins across the gap as adjacent Markov steps

### Requirement: Enforce explicit HMM parameters and observation-to-parameter identifiability
The backend SHALL require explicit `band`, `envelope_bin_ms`, `standardize_mode`, `state_count` (`2..8`), `covariance_type` (`diag` default, `spherical`, or `full`), `n_iter` (`50..500`), `tol`, `min_covar`, `random_seed`, and `restart_count`, and SHALL reject underdetermined models before fitting (`total_valid_bins < 3 * n_params` -> `INSUFFICIENT_OBSERVATIONS_FOR_COVARIANCE`).

#### Scenario: Underdetermined full-covariance model is rejected before fitting
- **WHEN** `covariance_type="full"` is requested with too few valid bins for the channel count and `state_count`
- **THEN** the backend returns `409 INSUFFICIENT_OBSERVATIONS_FOR_COVARIANCE` without running EM

### Requirement: Enforce a hard convergence gate and deterministic permutation-invariant labeling
The backend SHALL select the highest log-likelihood converged fit across `restart_count` seeds, verify finite positive-definite parameters and `monitor_.converged`, and fail with `409 HMM_DID_NOT_CONVERGE` if no restart converges. Converged states SHALL be deterministically labeled `HMM 1..K` with consistent permutation of emissions, covariances, transitions, and posteriors.

#### Scenario: Unconverged HMM never reaches the user as a valid result
- **WHEN** all deterministic restarts fail convergence or produce non-finite parameters
- **THEN** the API returns `409 HMM_DID_NOT_CONVERGE` with diagnostic iteration counts and no state sequence

#### Scenario: Converged state summaries are invariant to initial label permutation
- **WHEN** two fits converge to equivalent solutions with permuted latent state indices
- **THEN** deterministic post-fit relabeling produces identical `HMM 1..K` emission patterns, transitions, and occupancy

### Requirement: Report AIC/BIC, dual transitions, multi-seed ARI, and non-TDE-HMM provenance
The backend SHALL report `log_likelihood`, `n_params`, `aic`, `bic`, `n_iter_used`, `converged_restart_count / restart_count`, multi-seed ARI, optional bounded candidate-K BIC/AIC diagnostics, both learned Markov `transmat_` and empirical gap-safe Viterbi transitions, `µV`/`z` emission summaries, geometry-gated topomaps, `hmmlearn` version, and `model_family = "observation_space_gaussian_hmm_not_tde_hmm"`.

#### Scenario: Both learned Markov and empirical Viterbi transitions are reported
- **WHEN** a Gaussian-HMM fit converges on valid runs
- **THEN** the response includes `learned_transition_matrix` (`transmat_` in relabeled order) alongside `empirical_transition_matrix` computed without bridging gaps

### Requirement: Enforce cooperative cancellation, compute coordination, and deep-copy cache isolation
The backend SHALL wire `execution_context` into `prepare_continuous`, check cancellation between restarts and candidate-K diagnostics, acquire a `"batch"` compute lease, guard cache lookup/publish with pre-preparation `_generation`, and return deep-copied responses with refreshed `provenance["request_id"]` under `algorithm_version = "eeg-gaussian-hmm-v1"`.

#### Scenario: Cache invalidation during preparation prevents stale write-back
- **WHEN** recording caches are invalidated while `prepare_continuous` is executing
- **THEN** the in-flight HMM result is not written back to the cache
