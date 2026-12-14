# Proposal

## Why

The platform supports sliding-window functional connectivity states (Phase 5), which capture slow pairwise phase/coherence network switches over 10–30 second windows, but it lacks a fast time-resolved spatial co-activation analysis for band-limited EEG amplitude envelopes (e.g., Alpha or Beta burst spatial patterns). Adding an exploratory band-limited envelope co-activation pattern (CAP) module using existing `scipy` and `scikit-learn` primitives delivers sub-second spatial state dynamics without introducing heavy dependencies or claiming equivalence to any specific literature CAP protocol.

## What Changes

- Add a backend exploratory envelope CAP analysis (`exploratory-envelope-cap-v1`) over an explicit absolute recording-time interval using existing `contiguous_clean_segments` preprocessing, per-segment Hilbert amplitude envelope extraction, filter/Hilbert edge trimming, and non-overlapping integer-sample envelope binning (`envelope_bin_ms`).
- Require an explicit frequency band (`delta`/`theta`/`alpha`/`beta`/`gamma`), explicit channel standardization (`channel_zscore` default or `raw_uv`), explicit frame-selection policy (`all_valid` default or `gfp_quantile`), Euclidean KMeans (`K=2..8`), and deterministic state ordering (`CAP 1..K`).
- Report both original-scale (`µV`) and clustering-space (`z`) state mean patterns, geometry-gated 2D head topomaps (falling back explicitly when cortical spatial coverage is insufficient), gap-safe sequence summaries (occupancy, occurrence, duration, self-inclusive transitions), candidate-K silhouette diagnostics, and 5-seed ARI stability with full provenance.
- Add a dedicated Review panel (`review.envelope_cap`) with absolute-time state ribbon (visible gray unavailable gaps), state pattern topomap / channel bars, transition probabilities, diagnostics, immediate `IsStale` export blocking, and lossless `G17` CSV + `provenance_json` export.
- Naming discipline: v1 is explicitly labeled **探索性包络共激活模式 (Exploratory Envelope Co-Activation Patterns)** with data-driven labels `CAP 1..K`; literature CAP names are withheld unless independently validated against a specific published protocol.

## Capabilities

### New Capabilities

- `analysis/exploratory-envelope-cap`: Band-limited Hilbert envelope extraction, edge trimming, integer-sample binning, quality/gap isolation, KMeans clustering, geometry-gated topomaps, stability diagnostics, and provenance.
- `desktop/envelope-cap-review`: Review panel presentation, parameter controls, navigation, stale-state protection, and lossless CSV export for exploratory envelope CAP.

### Modified Capabilities

- None.

## Impact

- Backend: new typed request/response contracts, shared pure-NumPy/SciPy `envelope_features.py` primitive (designed for clean reuse by Phase 6B), CAP clustering primitive, service orchestration with cooperative cancellation and generation-guarded deep-copy cache, and `POST /api/recordings/{recording_id}/envelope-cap/analyze`.
- Desktop: new Review panel, ViewModel, controls, and API client using existing recording, Analysis montage/reference, and preprocessing snapshots.
- Dependencies & compatibility: zero new Python packages, zero database migrations, and zero changes to existing spectral, microstate, PAC, or dynamic connectivity endpoints.
