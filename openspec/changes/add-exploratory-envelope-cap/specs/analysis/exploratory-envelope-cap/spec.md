# Spec Delta

## Purpose

Defines reproducible, exploratory band-limited EEG envelope co-activation pattern (CAP) analysis over explicit recording-time intervals with strict clean-segment isolation, edge trimming, gap-safe state statistics, geometry-gated topomaps, and complete provenance.

## ADDED Requirements

### Requirement: Extract band-limited Hilbert envelopes on contiguous clean segments without gap bridging
The backend SHALL extract band-limited amplitude envelopes exclusively using `scope="contiguous_clean_segments"` preprocessing, computing the analytic signal via `scipy.signal.hilbert` independently on each contiguous clean run of each confirmed cortical channel, trimming `edge_trim_s = max(0.5, 3.0 / band_low_hz)` from both ends of every clean run, and rejecting incompatible filter/band or Nyquist settings before full preprocessing.

#### Scenario: Bad segments and filter edges do not contaminate neighboring clean bins
- **WHEN** a recording contains rejected artifact intervals or non-finite samples
- **THEN** filtering and Hilbert transform run independently per clean segment, edge-trimmed samples are marked unavailable, and mutating samples inside a rejected interval does not alter accepted envelope bins outside the trimmed boundary

#### Scenario: Incompatible filter or Nyquist band is rejected early
- **WHEN** the requested frequency band exceeds the preprocessing filter passband or Nyquist frequency
- **THEN** the backend rejects the request with a structured unavailable/validation error before running full-recording preprocessing

### Requirement: Aggregate envelopes onto an explicit absolute-time integer-sample bin grid
The backend SHALL partition `[start_s, end_s]` into non-overlapping integer-sample bins of `bin_samples = max(1, round(envelope_bin_ms * 1e-3 * sfreq_hz))` (with `envelope_bin_ms` in `[20.0, 1000.0]`, default `100.0`, and `MAX_ENVELOPE_BINS = 100_000`), omit any trailing partial bin, slice only the requested sample interval without copying the whole recording, and mark any bin overlapping rejected, edge-trimmed, or non-finite samples unavailable with a stable reason code.

#### Scenario: Bin coordinates and unavailable gaps are preserved
- **WHEN** envelope binning runs over `[start_s, end_s]` containing a rejected segment
- **THEN** every bin reports exact `start_sample`, `end_sample`, and sample-derived `start_s`, `end_s`, and `center_s`, and bins touching rejected or edge-trimmed samples remain `available = false` with a stable `unavailable_reason`

#### Scenario: Excessive bin count is rejected before allocation
- **WHEN** the requested interval and `envelope_bin_ms` would generate more than `100_000` bins
- **THEN** the backend fails immediately with `MAX_BINS_EXCEEDED` before preprocessing or clustering

### Requirement: Standardize channels explicitly and cluster valid bins reproducibly
The backend SHALL require at least 3 confirmed cortical channels in consistent order, support explicit `standardize_mode` (`channel_zscore` default or `raw_uv`) and `frame_selection_mode` (`all_valid` default or `gfp_quantile`), check distinct float64 rows without rounding, cluster with deterministic Euclidean KMeans (`K` in `2..8`), reject degenerate fits (`DEGENERATE_STATE_CLUSTERS`), and report both `µV` and `z` mean patterns.

#### Scenario: Channel z-score standardization preserves original-scale pattern summaries
- **WHEN** `standardize_mode="channel_zscore"` is enabled with one constant cortical channel
- **THEN** the constant channel is excluded from clustering with a recorded index/reason, `edge_scaling`/`channel_scaling` records per-channel means and stds, and each state reports both its clustering-space `z` pattern and original-scale `µV` pattern

#### Scenario: Degenerate or insufficient valid bins cannot fabricate states
- **WHEN** fewer valid distinct bins than `state_count` remain or KMeans yields fewer than `K` nonempty clusters
- **THEN** the API returns a structured 409 unavailable error with no fabricated state labels

### Requirement: Report gap-safe sequence statistics, diagnostics, and geometry-gated topomaps
The backend SHALL label states deterministically as `CAP 1..K`, compute gap-safe occupancy, occurrence rate, mean duration, and self-inclusive transition probabilities without bridging gaps, report candidate-K silhouette diagnostics and 5-seed ARI stability without overriding `K`, and generate 2D head topomaps only when cortical electrode geometry passes spatial coverage and convex-hull support gates.

#### Scenario: Insufficient spatial coverage disables 2D topomap without failing state clustering
- **WHEN** valid cortical channels are clustered but lack bilateral/anterior-posterior coverage for a full-head topomap
- **THEN** state clustering succeeds, `topomap_available` is `false` with an explicit reason, and per-channel pattern vectors remain available

### Requirement: Enforce cooperative cancellation, deep-copy cache isolation, and complete provenance
The backend SHALL pass `execution_context` into `prepare_continuous`, coordinate execution under a `"batch"` compute lease with periodic yields, capture cache `_generation` before preparation, store and return deep-copied responses with refreshed `provenance["request_id"]`, and label the output as exploratory (`algorithm_version = "exploratory-envelope-cap-v1"`).

#### Scenario: Cache invalidation during preparation prevents stale write-back
- **WHEN** recording caches are invalidated while `prepare_continuous` is executing
- **THEN** the in-flight result is not written back to the cache and subsequent requests recompute against the updated state

#### Scenario: Recorded electrode geometry is authoritative
- **WHEN** analysis provenance contains recorded electrode coordinates
- **THEN** CAP projects those coordinates, records their source, and never substitutes standard coordinates for missing recorded sites

#### Scenario: Cancellation and interactive work interrupt independent fits
- **WHEN** cancellation or interactive compute admission is requested during CAP analysis
- **THEN** independent native envelope operations and primary/candidate/stability fits release their batch leases between operations, cancellation prevents subsequent work and cache publication, and any active native call is allowed to return safely

#### Scenario: Raw fitting still reports descriptive z patterns
- **WHEN** `standardize_mode="raw_uv"` is selected
- **THEN** fitting uses raw nonconstant-channel envelopes while state summaries still report z patterns with recorded selected-bin means/stds and null constant-channel entries

#### Scenario: Equal occupancy and amplitude do not expose arbitrary cluster IDs
- **WHEN** two clusters have equal occupancy and mean amplitude and their raw KMeans IDs are permuted
- **THEN** lexicographic centroid order followed by first member bin index resolves ties and leaves CAP labels and transition rows unchanged
