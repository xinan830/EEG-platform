# Design

## Context

See `proposal.md` and the analysis/desktop delta specs. Existing EEG preprocessing supports `scope="contiguous_clean_segments"`, and `scipy.signal.hilbert` + `scikit-learn` `KMeans` are already locked in `backend/pyproject.toml`. Phase 6A delivers exploratory band-limited envelope co-activation patterns (`exploratory-envelope-cap-v1`) and simultaneously establishes a clean, pure-NumPy/SciPy `envelope_features.py` primitive so Phase 6B (`add-eeg-gaussian-hmm`) can later consume the exact same frozen envelope-binning and contiguous-run contract without duplicating signal-processing code.

## Goals / Non-Goals

**Goals:**
- Extract band-limited Hilbert envelopes strictly within contiguous clean segments with deterministic edge trimming and integer-sample binning.
- Support explicit channel standardization (`channel_zscore` / `raw_uv`) and optional GFP quantile frame selection while keeping original-scale (`µV`) state patterns alongside clustering-space (`z`) patterns.
- Reuse existing electrode geometry and convex-hull topomap gating so sparse or unilateral montages never produce extrapolated full-head maps.
- Enforce cooperative cancellation, `"batch"` compute coordination, generation-guarded deep-copy caching, and lossless `G17` CSV + `provenance_json` export.
- Keep all business files within the 400-line engineering contract soft limit.

**Non-Goals:**
- No Gaussian-HMM or `hmmlearn` dependency (deferred to Phase 6B).
- No TensorFlow, `osl-dynamics`, TDE-HMM, or DyNeMo.
- No clinical threshold claims or literature-specific CAP equivalence claims in v1.
- No database migration or changes to existing spectral, microstate, PAC, or dynamic connectivity endpoints.

## Decisions

1. **Shared `envelope_features.py` primitive under `app.scientific.primitives`**:
   - Accepts `prepared.data[grid.start_sample:grid.end_sample]` (zero-copy interval slice), `sfreq_hz`, `cortical_channels`, `channel_indices`, `band`, `envelope_bin_ms`, and `bad_intervals_samples` / `channel_bad_intervals_samples`.
   - Validates `low_hz`/`high_hz`/Nyquist compatibility and `MAX_ENVELOPE_BINS = 100_000` **before** running `prepare_continuous`.
   - Identifies contiguous valid runs per interval, computes `np.abs(scipy.signal.hilbert(run, axis=0))` on each valid run, trims `edge_trim_samples = int(math.ceil(max(0.5, 3.0 / band_low_hz) * sfreq_hz))` from both ends of each run, and bins valid samples into non-overlapping `bin_samples = max(1, round(envelope_bin_ms * 1e-3 * sfreq_hz))` bins.
   - Outputs both per-bin validity/reason records, `bin_features_uv` (float64 `(n_bins, n_ch)`), and contiguous valid run index spans (`valid_runs`) so Phase 6B can directly build HMM `lengths` sequences from the same frozen contract.

2. **Standardization, frame selection, and KMeans clustering (`envelope_cap_clustering.py`)**:
   - `standardize_mode`: `"channel_zscore"` (default; computes mean/std across valid selected bins, excludes channels with `std <= 1e-12` and records `excluded_constant_channel_indices`, `channel_means_uv`, `channel_stds_uv`) or `"raw_uv"`.
   - `frame_selection_mode`: `"all_valid"` (default) or `"gfp_quantile"` (retains bins whose spatial GFP across valid channels meets `gfp_quantile`, marking below-threshold bins `available = false` with `BELOW_GFP_THRESHOLD` without bridging across them).
   - Distinct-row check uses unrounded `float64` rows; degenerate KMeans fits (< `K` nonempty clusters) raise `DEGENERATE_STATE_CLUSTERS`.
   - State order: descending valid-bin occupancy, tie-break ascending original-scale mean envelope (`µV`), labeled `CAP 1..K`.

3. **Topomap geometry gate reuse**:
   - Reuse existing electrode coordinate lookup and convex-hull / bilateral / anterior-posterior coverage checks (`topomap_geometry.py` / `specparam_topomap.py` pattern). When coverage fails, set `topomap_available = false`, `topomap_unavailable_reason = ...`, and return per-channel values for bar rendering.

4. **Service orchestration, cancellation, and caching**:
   - Route: `POST /api/recordings/{recording_id}/envelope-cap/analyze`.
   - Capture `gen = self._generation` under `_cache_lock` before `prepare_continuous`, pass `EnvelopeCapExecutionControl` into `prepare_continuous(..., preprocessing_spec=OfflinePreprocessingSpec(..., scope="contiguous_clean_segments"))`, acquire `"batch"` lease on `ScientificComputeCoordinator`, store/return `model_copy(deep=True)` with refreshed `provenance["request_id"]`.

5. **WPF Review panel (`review.envelope_cap`)**:
   - Follow the hardened Phase 5 pattern: `PendingEnvelopeCapRefresh` merging `ForceRefresh` and `Debounce`, immediate `MarkStale` / `CanExport = false` on parameter change, full `JsonSerializer.Serialize(request)` dedup key, and `G17` + `provenance_json` CSV export.

## Risks / Trade-offs

- **Edge trimming shortens short clean segments** → Mitigate by reporting exact `valid_bin_count`, `coverage_ratio`, and `EDGE_TRIMMED` / `INSUFFICIENT_CLEAN_DURATION` reasons clearly; never pad or fabricate samples.
- **High-frequency binning on long intervals can produce many bins** → Mitigate with `MAX_ENVELOPE_BINS = 100_000` pre-check and `envelope_bin_ms >= 20.0` bound.
- **File size limits** → Split into `envelope_features.py`, `envelope_cap_clustering.py`, `envelope_cap_service.py`, and `envelope_cap_response.py`, each target <= 350 lines.

## Migration & Rollback Plan

- Purely additive feature; no DB migration or existing API changes. Rollback removes the new route, service registration, primitive exports, and WPF panel registration.
