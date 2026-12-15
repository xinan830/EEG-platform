# Tasks

## 1. Backend scientific contracts and shared envelope primitive

- [x] 1.1 Define typed request, response, bin-row, state-summary, topomap, diagnostics, and provenance contracts in `backend/app/models/envelope_cap.py` (rejecting non-finite floats and bounding `random_seed` and `envelope_bin_ms`).
- [x] 1.2 Implement shared `backend/app/scientific/primitives/envelope_features.py` with band/filter/Nyquist pre-validation, per-clean-run Hilbert envelope extraction, deterministic edge trimming, integer-sample binning (`MAX_ENVELOPE_BINS = 100_000`), zero-copy interval slicing, and contiguous `valid_runs` output.
- [x] 1.3 Implement `backend/app/scientific/primitives/envelope_cap_clustering.py` with `channel_zscore` / `raw_uv` standardization metadata, `all_valid` / `gfp_quantile` frame selection, Euclidean KMeans, `DEGENERATE_STATE_CLUSTERS` guard, original-scale (`µV`) + `z` patterns, gap-safe transitions, silhouette (`K=2..min(8, sil_distinct)`), 5-seed ARI, and geometry-gated state topomaps; export via `app.scientific.primitives`.
- [x] 1.4 Add deterministic unit tests covering known multi-state envelope recovery, rejected-interval mutation isolation, edge-trimming, label permutation invariance, constant-channel exclusion, and `MAX_BINS_EXCEEDED`.

## 2. Backend service, API, and documentation

- [x] 2.1 Implement `EnvelopeCapService` and `envelope_cap_response.py` with pre-preparation band/grid validation, `scope="contiguous_clean_segments"`, `execution_context` cooperative cancellation, `"batch"` compute lease, and generation-guarded deep-copy caching with `request_id` refresh.
- [x] 2.2 Register `POST /api/recordings/{recording_id}/envelope-cap/analyze` and `app.state.envelope_cap_service`, preserving all existing endpoints; add API, cancellation, and cache-race tests.
- [x] 2.3 Document algorithm semantics, edge trimming, scaling metadata, non-clinical exploratory boundary, and lossless provenance in `docs/algorithms/exploratory-envelope-cap.md`.

## 3. WPF Review panel and lossless export

- [x] 3.1 Add desktop contracts, `IEnvelopeCapClient`, and HTTP client mapping using explicit recording, Analysis montage/reference, and preprocessing snapshots.
- [x] 3.2 Add `EnvelopeCapReviewViewModel`, `RecordingReviewViewModel.EnvelopeCap.cs`, and `EnvelopeCapReviewPanel.xaml` (+ ribbon/topomap/bar controls) with `PendingEnvelopeCapRefresh`, immediate `IsStale` export blocking, and fallback channel-bar rendering when `topomap_available = false`.
- [x] 3.3 Implement lossless `G17` CSV export with `provenance_json`, `[Bins]`, `[StateSummaries]`, `[StatePatterns]`, `[Transitions]`, `[SilhouetteCandidates]`, and `[Stability]`; add targeted WPF tests for stale-response rejection (`PendingGate`), `ForceRefresh` retention, and lossless CSV export.

## 4. Verification and delivery gate

- [x] 4.1 Run targeted backend CAP + architecture facade tests and targeted WPF `EnvelopeCap` tests; verify all pass.
- [x] 4.2 Run `openspec validate add-exploratory-envelope-cap --strict --no-interactive`, `backend/scripts/check_file_sizes.py`, and `git diff --check`.
- [ ] 4.3 Run one synthetic known-state envelope case and one authorized representative recording end-to-end through API and Review panel; verify time alignment, gap isolation, topomap gating, and CSV fidelity before archiving 6A.

  Real-recording HTTP portion completed on 2026-12-14; see [stage replay evidence](../fix-research-analysis-audit-contract/real-recording-validation-2026-12-14.md). REF/AVG baseline, AVG ICA and GFP-selection cases returned valid results; automatic rejection may leave no common clean bins. Interactive Review/CSV acceptance remains open.

## 5. Root-cause corrections from implementation review

- [x] 5.1 Resolve electrode geometry from analysis provenance, preserve its source in output, and reject standard-coordinate substitution when recorded geometry is incomplete.
- [x] 5.2 Block exports synchronously on every request parameter/input invalidation, including random seed; retain exact-request deduplication and forced pending refresh intent.
- [x] 5.3 Yield compute leases between preprocessing, native envelope operations, and independent clustering fits; check cancellation before/after fits and before cache publication.
- [x] 5.4 Make state ordering independent of raw cluster IDs in occupancy/amplitude ties; report descriptive z patterns and scaling metadata in both fit modes.
- [x] 5.5 Verify recorded geometry, cancellation/interactive admission, tied-state labels, dual-scale patterns, and genuinely late desktop responses with targeted regressions; record evidence without claiming manual acceptance.
