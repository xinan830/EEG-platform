# Design

## Context

See `proposal.md` for motivation and `specs/analysis/dynamic-connectivity-states/spec.md` plus `specs/desktop/dynamic-connectivity-review/spec.md` for observable behavior. The existing scientific primitive in `backend/app/scientific/primitives/connectivity.py` accepts float64 `(samples, channels)` signals in Volts and returns a symmetric dimensionless matrix for wPLI, magnitude-squared coherence, or PLV. It performs its own non-overlapping epoch and amplitude quality checks. The Analysis signal and montage snapshot are the scientific input; the Viewer display montage must not silently replace them.

## Goals / Non-Goals

**Goals:**

- Define a bounded, reproducible sliding-window analysis that reuses the existing connectivity estimator and keeps one ordered channel basis across all windows.
- Make window timing, sample rounding, quality exclusions, clustering settings, state summaries, stability diagnostics, cache identity, and API failures explicit before implementation.
- Keep per-window matrices inside the backend calculation; return labels and quality/timing rows plus state-average matrices so response size does not scale with channel-count squared for every window.
- Keep the WPF client a renderer and exporter of backend values.

**Non-Goals:**

- No new connectivity formula, HMM, dynamic causal model, source localization, or learned anatomical interpretation.
- No automatic selection or relabeling of the requested state count based on silhouette.
- No database migration, persisted run artifact, new numerical dependency, or changes to the existing static connectivity endpoint.

## Decisions

1. **Reuse the existing window estimator, then reduce matrices to a fixed feature basis.** For every accepted window, call `compute_functional_connectivity` with the request's metric, band, ordered Analysis channels, and no hidden amplitude threshold. The explicit preprocessing artifact policy owns rejection; the primitive always rejects non-finite epochs and supports an explicit amplitude limit only for direct callers. Flatten the strict upper triangle in the stable channel order for clustering, while accumulating unmodified matrices by assigned state for state means. Reject a window if it cannot produce a matrix on the common channel basis; never pad missing edges or silently change feature dimensions. A bespoke estimator was rejected because it would create a second implementation of wPLI/coherence/PLV.

2. **Use full windows on an explicit absolute-time sample grid.** Convert the requested start to the first sample at or after `start_s` using `ceil(start_s * sfreq_hz)`. Window starts advance by `max(1, round(step_s * sfreq_hz))` samples; each window has `round(window_s * sfreq_hz)` samples. Include only windows whose exclusive end is within both the requested interval and recording. Report start, end, and center from sample indices divided by the original `sfreq_hz`, not from nominal decimal inputs. The final partial window is omitted. This avoids fractional-sample ambiguity and makes returned time coordinates directly reproducible.

3. **Apply quality rejection before clustering and preserve gaps.** Under explicit `artifact_rejection.policy = "reject"`, a window is unavailable if its sample interval intersects a global rejected interval or any rejected interval for a selected channel. All policies reject non-finite data; `none` and `annotate` do not add an implicit amplitude gate. Preserve the original window-grid index and stable reason code. Require identical ordered channels from every accepted matrix. A channel-basis mismatch makes that window unavailable and is reported. Labels are assigned only to valid windows. Transition counts use only successive grid indices with both windows valid; they never bridge one or more unavailable windows. Self transitions are included in the row-normalized transition matrix and identified in the UI.

4. **Use Euclidean KMeans with explicit edge-wise scaling and no automatic K choice.** The requested state count defaults to 4 and is bounded to 2–8. Euclidean KMeans uses fixed `n_init=10`, `max_iter=300`, and the request seed for the primary fit. Per-edge z-score is configurable and defaults off, preserving differences in absolute edge strength; when enabled, compute each edge's mean and standard deviation across valid windows, exclude zero-variance edges with a recorded reason, and use only transformed values for clustering. State-average matrices are always averaged from original, untransformed connectivity matrices. Candidate K silhouette is diagnostic over K=2 through `min(8, valid_window_count - 1)`; it never changes the requested K. Use a deterministic sample of at most 1,000 valid windows for silhouette when the full set is larger, and record sample size and seed. Refit the requested K five times with deterministic seeds derived from the request seed and report mean/minimum ARI against the primary partition. Other distances and clustering algorithms were rejected for v1 to keep interpretation and validation bounded.

5. **Define summary statistics on the sampled state sequence.** Occupancy is each state's valid labeled-window count divided by all valid windows. Occurrence rate is the number of contiguous same-state runs per valid minute; a run ends at a state change or unavailable grid window. Mean duration is the mean run length multiplied by `step_s` (with one step assigned to a one-window run). Transition probabilities are row-normalized counts of adjacent valid grid windows, including self transitions; rows with no observed outgoing transitions are null with an explicit unavailable reason. Report total valid duration and coverage separately so gaps cannot be mistaken for low occupancy.

6. **Keep request and response typed and bounded.** Add a typed `POST /api/recordings/{recording_id}/connectivity/states` contract. The request includes absolute `start_s`/`end_s`, metric, existing band key, `window_s`, `step_s`, `state_count`, `standardize_edges`, `random_seed`, and repeat count fixed at five in v1. Reject invalid ranges, unsupported metric/band, `step_s > window_s`, more than 20,000 generated windows, fewer valid windows than requested states, and fewer than two non-constant edge features with stable error codes. Return per-grid-row time, availability/reason, and nullable state ID; state-average matrices; occupancy, occurrence, duration, transition data; silhouette diagnostics; stability; and full provenance. Do not return a matrix for every window. The desktop export writes those exact values and explicit dimensionless edge units without recomputation.

7. **Use a bounded in-memory result cache keyed by scientific inputs.** Cache identity includes source file identity, normalized interval and sample grid, ordered channels, Analysis montage/reference, preprocessing snapshot, metric/band, quality policy, all window and clustering parameters, and algorithm version. Do not persist derived output in SQLite. Cache size and eviction follow the existing analysis cache conventions; a request that differs in any scientific input cannot reuse the result. Cancellation is checked between windows, silhouette candidates, and repeated fits; release compute coordination between bounded window batches so interactive preview work can proceed.

8. **Keep the desktop panel as a projection of backend results.** The Review ViewModel owns request revision/cancellation and rejects stale responses when recording, interval, Analysis montage/reference, or preprocessing identity changes. The panel shows absolute time, visible unavailable gaps, the requested parameters, state matrices, self-inclusive transition probabilities, coverage and stability. State names remain `State 1..K`. CSV export preserves backend time, labels, unavailable reasons, channel order, matrix values, units, summaries, and provenance.

## Risks / Trade-offs

- **Windowed connectivity estimates can be unstable with too few clean epochs** → enforce the existing primitive's minimum clean-epoch rule per window and expose accepted/total counts; do not interpret low coverage as a valid full-recording model.
- **KMeans and silhouette can be sensitive to initialization and feature scaling** → freeze estimator settings, record seed and edge scaling, expose candidate-K silhouette only as a diagnostic, and report repeated-fit ARI without claiming clinical or biological validation.
- **A large interval can consume CPU and memory** → cap the request at 20,000 windows, process matrices in bounded batches, discard per-window matrices after feature extraction, and return only state means plus compact per-window rows.
- **Overlapping windows are not independent observations** → label occupancy and duration as window-grid estimates and record window length and step; do not present them as independent events.
- **Sample-grid rounding can shift nominal boundaries by a fraction of a sample** → derive and return all actual times from integer sample indices and record `sfreq_hz`, start/end sample indices, and effective window/step samples.
- **Changing the Analysis reference changes the network basis and result** → include the effective reference/montage and preprocessing snapshot in the request provenance and cache key; never inherit Viewer-only montage state.

## Re-review correctness decisions

- Connectivity estimates average per-frequency-bin metric estimates arithmetically over the selected half-open band after clean-epoch estimation. The primitive has no implicit amplitude rejection; API services use the configured artifact preprocessing policy and record its effective quality settings. Static and dynamic result versions are bumped together when this behavior changes.

- Shared preparation is single-flight, but cancellation belongs to each caller. If the preparation owner is cancelled, its waiting callers check their own cancellation and may elect a replacement owner. Scientific or read errors remain errors and are not retried as cancellations. Detach the failed flight before notifying waiters.
- The state ribbon partitions overlapping windows at midpoints between adjacent centers, extending only the first/last display cells to the analyzed window bounds. The same half-open display cells drive drawing and click selection; the final endpoint belongs to the last cell. Unavailable cells stay gray. This is a display projection, not a change to backend window support or duration statistics.
- Invalidate export immediately on a scientific parameter/input change and throughout debounce or registration. Reuse a result only when it was current before the refresh and the full serialized request still matches; cancelled refreshes do not restore export.
- Count distinct patterns using the actual float64 fitting rows, without decimal rounding. The recorded `std > 1e-12` feature-variance policy remains the declared variance gate. A primary fit producing fewer than K nonempty clusters is unavailable with `DEGENERATE_STATE_CLUSTERS`, not an empty/NaN state summary.
- State-average matrices share a visible absolute 0–1 color scale. Equal colors represent equal connectivity values across states, and the diagonal is excluded from strength interpretation.

## Migration Plan

1. Implement the scientific orchestration, typed API and response, bounded cache, and focused backend tests under a new algorithm version; leave the existing static connectivity endpoint untouched.
2. Add the WPF API contract/client and Review panel, then verify request snapshot alignment, stale-response handling, and faithful CSV export.
3. Validate OpenSpec and focused scientific/API/UI checks, and record a synthetic known-pattern result plus a representative recording measurement. No existing stored data is migrated.
4. Roll back by removing the new route, panel registration, and cache entry point. Existing static connectivity results and endpoints remain usable because the change adds no schema migration and does not rewrite stored data.
