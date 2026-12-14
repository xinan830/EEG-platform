# Proposal

## Why

Phase 6A (`add-exploratory-envelope-cap`) groups individual envelope bins by instantaneous spatial similarity without modeling temporal Markov transitions or emission covariances. Adding a lightweight observation-space Gaussian Hidden Markov Model (`eeg-gaussian-hmm-v1`) over the frozen band-limited envelope features enables principled sequence modeling (Viterbi state decoding, learned transition matrix, log-likelihood, and AIC/BIC) without introducing TensorFlow or claiming equivalence to OSL-Dynamics TDE-HMM/DyNeMo.

## Hard Prerequisites

1. **Phase 6A archived**: `add-exploratory-envelope-cap` must be implemented, verified, and archived so `envelope_features.py` and its contiguous-run quality mask are frozen before Phase 6B implementation starts.
2. **`hmmlearn` dependency & packaging audit**: Before writing any solver code, `hmmlearn` must pass an explicit Phase-0-style audit verifying BSD-3-Clause license, Windows x64 + Python 3.12.0 wheel availability, `>=3.10,<3.13` lock compatibility, clean import alongside `numpy`/`scipy`/`scikit-learn`, and PyInstaller frozen-backend bundling.

## What Changes

- Add an independent backend Gaussian-HMM service (`POST /api/recordings/{recording_id}/gaussian-hmm/analyze`, `algorithm_version = "eeg-gaussian-hmm-v1"`) reusing 6A's `contiguous_clean_segments` Hilbert envelope extractor and `valid_runs` sequence boundaries (`lengths = [len(run_1), ...]`).
- Enforce explicit model specification (`state_count`, `covariance_type` in `diag`/`spherical`/`full`, `n_iter`, `tol`, `min_covar`, `random_seed`, `restart_count`), parameter-identifiability observation sufficiency checks, and a **hard convergence gate** (`HMM_DID_NOT_CONVERGE` rejects unconverged fits rather than returning fabricated sequences).
- Report deterministic state ordering (`HMM 1..K`), both learned Markov `transmat_` and empirical gap-safe Viterbi transition probabilities, original-scale (`µV`) and standardized (`z`) emission means/variances, geometry-gated topomaps, `log_likelihood`/`aic`/`bic`, optional bounded candidate-K BIC/AIC diagnostics, and multi-seed ARI stability across converged restarts.
- Add an independent Review panel (`review.gaussian_hmm`) clearly labeled as observation-space Gaussian-HMM (distinct from CAP and not TDE-HMM/DyNeMo), with convergence status, dual transition views, stale-export blocking, and lossless `G17` CSV + `provenance_json` export.

## Capabilities

### New Capabilities

- `analysis/eeg-gaussian-hmm`: Sequence-segmented Gaussian-HMM fitting, identifiability and convergence gates, dual transition reporting, AIC/BIC/ARI diagnostics, and provenance.
- `desktop/gaussian-hmm-review`: Independent Review panel for Gaussian-HMM sequences, convergence status, dual transition matrices, diagnostics, and lossless export.

### Modified Capabilities

- None.

## Impact

- Backend: new dependency `hmmlearn` (locked after Gate 0 audit), new contracts, HMM primitive, service, API route; zero changes to 6A CAP, Phase 5 dynamic connectivity, or any existing endpoint.
- Desktop: independent Review panel (`review.gaussian_hmm`), ViewModel, and API client.
