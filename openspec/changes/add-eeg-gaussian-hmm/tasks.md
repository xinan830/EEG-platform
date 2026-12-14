# Tasks

## 0. Prerequisite Gates (Must Pass Before Solver Code)

- [ ] 0.1 Confirm Phase 6A (`add-exploratory-envelope-cap`) is implemented, verified, and archived with frozen `envelope_features.py` contract.
- [ ] 0.2 Audit `hmmlearn` (BSD-3-Clause, Windows x64 `cp312` wheel, `>=3.10,<3.13` `uv lock --check`, clean import with `numpy`/`scipy`/`scikit-learn`, and PyInstaller frozen-backend bundling) and record findings before adding solver code.

## 1. Backend scientific contracts and Gaussian-HMM primitive

- [ ] 1.1 Define typed request, response, bin-row, state-summary, dual-transition, diagnostics, and provenance contracts in `backend/app/models/gaussian_hmm.py` (rejecting non-finite floats and bounding `n_iter`, `tol`, `min_covar`, `random_seed`).
- [ ] 1.2 Implement `backend/app/scientific/primitives/gaussian_hmm.py` reusing `envelope_features.py` (`lengths` per contiguous clean run, `RUN_TOO_SHORT_FOR_HMM`), `n_params` identifiability gate (`INSUFFICIENT_OBSERVATIONS_FOR_COVARIANCE`), multi-start EM fitting, hard `HMM_DID_NOT_CONVERGE` gate, permutation-invariant `HMM 1..K` relabeling, `aic`/`bic`, dual transitions, and multi-seed ARI; export via `app.scientific.primitives`.
- [ ] 1.3 Add deterministic synthetic tests covering known Markov-switching Gaussian envelope recovery, gap-boundary transition resets (`lengths`), label permutation invariance, underdetermined `full` covariance rejection, and forced non-convergence (`HMM_DID_NOT_CONVERGE`).

## 2. Backend service, API, and documentation

- [ ] 2.1 Implement `GaussianHmmService` and `gaussian_hmm_response.py` with pre-preparation band/grid validation, `scope="contiguous_clean_segments"`, `execution_context` cooperative cancellation across restarts and candidate-K diagnostics, `"batch"` compute lease, and generation-guarded deep-copy caching with `request_id` refresh.
- [ ] 2.2 Register `POST /api/recordings/{recording_id}/gaussian-hmm/analyze` and `app.state.gaussian_hmm_service`, preserving 6A CAP and all existing endpoints; add API, cancellation, and cache-race tests.
- [ ] 2.3 Document model assumptions, `lengths` gap isolation, convergence gate, dual transition semantics, and explicit non-TDE-HMM boundary in `docs/algorithms/eeg-gaussian-hmm.md`.

## 3. WPF Review panel and lossless export

- [ ] 3.1 Add desktop contracts, `IGaussianHmmClient`, and HTTP client mapping using explicit recording, Analysis montage/reference, and preprocessing snapshots.
- [ ] 3.2 Add `GaussianHmmReviewViewModel`, `RecordingReviewViewModel.GaussianHmm.cs`, and `GaussianHmmReviewPanel.xaml` (+ Viterbi ribbon, emission topomap/bar, and dual-transition views) with convergence indicator, `PendingGaussianHmmRefresh`, and immediate `IsStale` export blocking.
- [ ] 3.3 Implement lossless `G17` CSV export with `provenance_json`, learned vs empirical transitions, AIC/BIC, and stability seeds/ARIs; add targeted WPF tests for stale-response rejection (`PendingGate`), `ForceRefresh` retention, and lossless CSV export.

## 4. Verification and delivery gate

- [ ] 4.1 Run targeted backend Gaussian-HMM + architecture facade tests and targeted WPF `GaussianHmm` tests; verify all pass.
- [ ] 4.2 Run `openspec validate add-eeg-gaussian-hmm --strict --no-interactive`, `backend/scripts/check_file_sizes.py`, `uv lock --check`, and `git diff --check`.
- [ ] 4.3 Run one synthetic Markov-switching case and one authorized representative recording end-to-end through API and Review panel; verify convergence, gap isolation, dual transitions, and CSV fidelity before archiving 6B.
