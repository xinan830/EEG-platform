# Design

## Context

See `proposal.md` and the analysis/desktop delta specs. Phase 6B reuses Phase 6A's verified envelope values and clean-run contract; 6A manual acceptance/archival and frozen HMM packaging verification remain outstanding. Source imports are not frozen-build evidence. This is observation-space Gaussian-HMM over band-limited EEG envelope bins, without TensorFlow, `osl-dynamics`, TDE-HMM or DyNeMo.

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

1. **Gate 0 — Separate dependency and frozen delivery evidence**:
   - Audit `hmmlearn` (stable release, BSD-3-Clause, Windows x64 `cp312` wheel, `uv lock --check` under `>=3.10,<3.13`).
   - Verify the actual PyInstaller backend built by `build_release.ps1` imports `hmmlearn.hmm.GaussianHMM` and its native extension and passes `/api/health` before merge/release acceptance. `tasks.md:0.3` remains unchecked until that build has run. There is no maintained `backend/brain_backend.spec`.

2. **Sequence Segmentation (`lengths`) without Gap Bridging**:
   - Consume `valid_runs` from 6A's `envelope_features.py`.
   - Drop runs shorter than `min_run_bins = max(5, state_count)` and mark their bins `available = false` with `RUN_TOO_SHORT_FOR_HMM`.
   - Concatenate remaining runs into `(N_valid, D)` and `lengths = [len(run_1), ...]`, passing `(X, lengths)` to `GaussianHMM.fit` and `GaussianHMM.predict` (Viterbi).

3. **Parameter Count & Identifiability Gate**:
   - `n_params = (K - 1) + K * (K - 1) + K * D + cov_params`, where `cov_params` is `K * D` (`diag`), `K` (`spherical`), or `K * D * (D + 1) // 2` (`full`).
   - Require `total_valid_bins >= 3 * n_params` before fitting; otherwise raise `INSUFFICIENT_OBSERVATIONS_FOR_COVARIANCE`.

4. **Multi-Start Fitting, Hard Convergence Gate & Deterministic Relabeling**:
   - Run `restart_count` (default 5) deterministic seeds (`random_seed + 101 * i`). Require at least two finite likelihood-history values, no material decrease, and final improvement below `tol`; iteration exhaustion alone is not convergence. Floating-point decrease allowance is `max(1e-8, 64 * eps64 * max(1, abs(history)))`. The final score must also be finite and not materially below the last monitored likelihood. Require valid stochastic initial/transition probabilities and finite symmetric positive-definite covariance. Cancellation is checked at EM report boundaries.
   - If zero restarts converge, raise `HMM_DID_NOT_CONVERGE`.
   - Select best accepted fit by highest `log_likelihood`. Order descending Viterbi occupancy, ascending empirical mean/centroid and first member, followed by fitted mean/covariance/initial probability/posterior content for unused-state ties. Raw latent IDs never break ties; indistinguishable keys return `AMBIGUOUS_HMM_STATE_LABELS`. All exposed emissions, transition axes and posterior columns use that permutation.
   - Emission means and marginal variances come from the fitted Gaussian parameters, not Viterbi sample statistics. Inverse-transform means by `mu_uv = mu_z * sigma_uv + mean_uv` and covariance by the outer channel scale. Both modes expose descriptive z means on the retained valid-bin basis. Excluded constant-channel emissions are null and explicitly documented in scaling metadata; an unused Viterbi state retains real fitted emissions. Mean/max envelope summaries summarize fitted means over fitted channels.
   - Compute ARI across all converged restarts against the best converged partition and report `converged_restart_count / restart_count`.

5. **Bounded Candidate-K Diagnostics & Dual Transitions**:
   - Optional candidate-K (`K = 2..min(6, max_feasible_k)`) BIC/AIC diagnostics capped by identifiability and cooperative cancellation; never overrides requested `K`.
   - Return both `learned_transition_matrix` (`transmat_`) and `empirical_transition_matrix` (adjacent valid Viterbi steps, never bridging gaps).

6. **Independent Service, API, Cache & WPF Panel**:
   - Route: `POST /api/recordings/{recording_id}/gaussian-hmm/analyze`.
   - Generation-guarded deep-copy cache; cancellation checks before/after native operations and copying, on cache-hit returns, and before publication. Shared `EnvelopeAnalysisExecutionControl` releases batch admission between preprocessing, envelope operations, geometry preparation, model fits and decoding. A native step remains indivisible.
   - Recorded geometry comes from analysis provenance and participates in cache identity; incomplete recorded geometry is never mixed with template coordinates. Record the coordinate source and exact standard montage when used. A map requiring an excluded constant-channel emission is unavailable, rather than interpolating fabricated values.
   - Independent WPF panel `review.gaussian_hmm` invalidates export synchronously before debounce/registration and shared-input cancellation, observes random seed, preserves exact-request reuse and forced pending intent, and rejects genuinely late responses. Nullable emission fields are synchronized across Python, C# rendering and CSV (empty field for unavailable values); no alternate old result reader is introduced.
   - Scientific fitting/validation, result contracts, emission projection and orchestration have separate owners (`gaussian_hmm_fitting.py`, `gaussian_hmm_types.py`, `gaussian_hmm_states.py`, `gaussian_hmm.py`) below the 400-line target. The pinned solver covariance adapter explicitly handles hmmlearn 0.3.3's repeated spherical storage.

## Risks / Trade-offs

- **Full covariance in high-channel montages (`D >= 19`)** → `K * D * (D + 1) / 2` grows quadratically; mitigated by defaulting `covariance_type="diag"` and enforcing `total_valid_bins >= 3 * n_params`.
- **Slow EM convergence on noisy segments** → Mitigated by `restart_count=5`, `n_iter` bound `50..500`, cooperative cancellation between restarts, and hard `HMM_DID_NOT_CONVERGE` gate.
- **`hmmlearn` packaging issues on Windows frozen backend** → Source compatibility is established separately. Frozen validation remains a required unchecked acceptance gate; neither source tests nor CLI configuration changes mark it complete.

## Migration & Rollback Plan

- Purely additive; rollback removes the new route, service, panel, and `hmmlearn` dependency lock entry with zero impact on 6A CAP or existing features.
