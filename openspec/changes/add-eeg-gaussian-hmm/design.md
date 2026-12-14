# Design

## Context

See `proposal.md` and the analysis/desktop delta specs. Phase 6B builds strictly on top of Phase 6A's archived `envelope_features.py` primitive and introduces `hmmlearn` only after an explicit dependency and Windows packaging audit. It stays strictly within observation-space Gaussian-HMM over band-limited EEG envelope bins and explicitly avoids TensorFlow, `osl-dynamics`, TDE-HMM, or DyNeMo.

## Goals / Non-Goals

**Goals:**
- Audit and lock `hmmlearn` cleanly for Windows x64 + Python 3.12.0 while preserving `>=3.10,<3.13`.
- Reuse 6A's frozen `envelope_features.py` and pass `lengths` per contiguous clean run so HMM transitions never cross bad segments or edge-trimmed gaps.
- Enforce observation-to-parameter identifiability and hard EM convergence gates (`HMM_DID_NOT_CONVERGE`).
- Report both learned Markov `transmat_` and empirical gap-safe Viterbi transitions, AIC/BIC, multi-seed ARI, original-scale (`µV`) + `z` emission patterns, and geometry-gated topomaps.
- Maintain strict separation from 6A CAP in API, cache, algorithm version (`eeg-gaussian-hmm-v1`), and WPF Review panel (`review.gaussian_hmm`).

**Non-Goals:**
- No TDE-HMM, DyNeMo, variational inference, or TensorFlow/PyTorch dependency.
- No automatic model-selection override of user-requested `state_count`.
- No database migration or changes to 6A CAP or earlier algorithms.

## Decisions

1. **Gate 0 — Dependency & Packaging Audit before Implementation**:
   - Audit `hmmlearn` (stable release, BSD-3-Clause, Windows x64 `cp312` wheel, `uv lock --check` under `>=3.10,<3.13`).
   - Verify PyInstaller frozen-backend build (`brain_backend.spec`) imports `hmmlearn.hmm.GaussianHMM` cleanly and passes `/api/health` before merging solver code.

2. **Sequence Segmentation (`lengths`) without Gap Bridging**:
   - Consume `valid_runs` from 6A's `envelope_features.py`.
   - Drop runs shorter than `min_run_bins = max(5, state_count)` and mark their bins `available = false` with `RUN_TOO_SHORT_FOR_HMM`.
   - Concatenate remaining runs into `(N_valid, D)` and `lengths = [len(run_1), ...]`, passing `(X, lengths)` to `GaussianHMM.fit` and `GaussianHMM.predict` (Viterbi).

3. **Parameter Count & Identifiability Gate**:
   - `n_params = (K - 1) + K * (K - 1) + K * D + cov_params`, where `cov_params` is `K * D` (`diag`), `K` (`spherical`), or `K * D * (D + 1) // 2` (`full`).
   - Require `total_valid_bins >= 3 * n_params` before fitting; otherwise raise `INSUFFICIENT_OBSERVATIONS_FOR_COVARIANCE`.

4. **Multi-Start Fitting, Hard Convergence Gate & Deterministic Relabeling**:
   - Run `restart_count` (default 5) deterministic seeds (`random_seed + 101 * i`); keep only converged fits (`monitor_.converged == True`, finite `score(X, lengths)`, valid stochastic `startprob_`/`transmat_`, finite positive-definite `covars_`).
   - If zero restarts converge, raise `HMM_DID_NOT_CONVERGE`.
   - Select best converged fit by highest `log_likelihood`; relabel states `HMM 1..K` by descending Viterbi occupancy (tie-break ascending original-scale mean envelope), permuting `means_`, `covars_`, `startprob_`, `transmat_`, and Viterbi labels consistently.
   - Compute ARI across all converged restarts against the best converged partition and report `converged_restart_count / restart_count`.

5. **Bounded Candidate-K Diagnostics & Dual Transitions**:
   - Optional candidate-K (`K = 2..min(6, max_feasible_k)`) BIC/AIC diagnostics capped by identifiability and cooperative cancellation; never overrides requested `K`.
   - Return both `learned_transition_matrix` (`transmat_`) and `empirical_transition_matrix` (adjacent valid Viterbi steps, never bridging gaps).

6. **Independent Service, API, Cache & WPF Panel**:
   - Route: `POST /api/recordings/{recording_id}/gaussian-hmm/analyze`.
   - Generation-guarded deep-copy cache, cooperative cancellation across preprocessing/restarts/diagnostics, `"batch"` compute lease, and independent WPF panel `review.gaussian_hmm` with `PendingGaussianHmmRefresh`, `IsStale` export blocking, and `G17` CSV + `provenance_json`.

## Risks / Trade-offs

- **Full covariance in high-channel montages (`D >= 19`)** → `K * D * (D + 1) / 2` grows quadratically; mitigated by defaulting `covariance_type="diag"` and enforcing `total_valid_bins >= 3 * n_params`.
- **Slow EM convergence on noisy segments** → Mitigated by `restart_count=5`, `n_iter` bound `50..500`, cooperative cancellation between restarts, and hard `HMM_DID_NOT_CONVERGE` gate.
- **`hmmlearn` packaging issues on Windows frozen backend** → Caught in Gate 0 before any solver code is written; if blocked, Phase 6B halts cleanly without impacting 6A.

## Migration & Rollback Plan

- Purely additive; rollback removes the new route, service, panel, and `hmmlearn` dependency lock entry with zero impact on 6A CAP or existing features.
