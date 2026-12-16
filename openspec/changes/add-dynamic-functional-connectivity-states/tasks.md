# Tasks

## 1. Backend scientific contract and estimator

- [x] 1.1 Add typed dynamic-connectivity request, response, window-row, state-summary, diagnostics, provenance, and stable error contracts; verify required/default/range validation and explicit time/unit fields with model-level tests.
- [x] 1.2 Implement absolute sample-grid window generation, rejected-interval checks, common-channel enforcement, per-window reuse of `compute_functional_connectivity`, and unavailable-reason propagation; verify rounding, last-partial-window omission, non-finite data, rejected gaps, and channel mismatch with focused synthetic tests.
- [x] 1.3 Implement Euclidean KMeans, optional per-edge z-score, original-scale state matrices, candidate-K silhouette diagnostics, five-fit ARI stability, and state-sequence summaries; verify deterministic seeds, constant-feature handling, gap-safe transitions, self transitions, occupancy, occurrence, and duration using synthetic network-feature fixtures with known states.

## 2. Backend service and API

- [x] 2.1 Add bounded batching, cancellation checks, bounded in-memory cache identity, and compute-coordinator yielding around dynamic window batches; verify cancellation releases resources and cache identity changes for each scientific input.
- [x] 2.2 Add the typed dynamic-connectivity route with structured errors and provenance while leaving the static connectivity route unchanged; verify success payload, invalid request codes, insufficient data, maximum-window rejection, and static-endpoint contract in focused API tests.
- [x] 2.3 Document endpoint settings, absolute-time/sample-grid semantics, quality policy, dimensionless matrix units, clustering diagnostics, and non-clinical interpretation in the capability documentation; verify examples match the typed API schema.

## 3. WPF Review panel

- [x] 3.1 Add typed API client contracts and request mapping for the selected recording, Analysis reference/montage, preprocessing snapshot, interval, and clustering settings; verify serialization preserves channel order and absolute seconds.
- [x] 3.2 Add the Review ViewModel and panel for state ribbon, visible unavailable gaps, state-average matrix, transition probabilities, coverage, silhouette, and ARI; verify an older request cannot replace a newer recording or parameter selection.
- [x] 3.3 Add CSV export of backend window rows, matrices, summaries, units, channel order, and provenance without desktop recomputation; verify quoting, null/reason handling, and exported values against a backend response fixture.

## 4. Integration and delivery checks

- [x] 4.1 Run focused backend dynamic-connectivity and API tests plus focused WPF contract/panel tests; verify all are green and record commands/results in the change evidence.
- [x] 4.2 Run `openspec validate add-dynamic-functional-connectivity-states --strict --no-interactive`, `backend/scripts/check_file_sizes.py`, and `git diff --check`; verify the change validates, new business files meet the 400-line target or have a policy review, and no whitespace errors remain.
- [ ] 4.3 Run one synthetic known-state case and one representative recording through the API and Review panel; verify time alignment, common channels, quality gaps, deterministic rerun provenance, state summaries, and CSV contents agree end to end.

  Real-recording HTTP portion completed on 2026-12-14; see [stage replay evidence](../fix-research-analysis-audit-contract/real-recording-validation-2026-12-14.md). PLV/wPLI/coherence, both references and simulated AVG ICA were exercised; label repeats and original-scale matrices were checked. Interactive Review/CSV acceptance remains open.

## 5. Re-review correctness fixes

- [x] 5.1 Isolate shared-preparation owner cancellation from live waiters; verify takeover succeeds and scientific/read failures propagate without retry.
- [x] 5.2 Use one midpoint-based display partition for overlapping-window rendering and selection; verify unavailable cells stay gray and clicks select the displayed window.
- [x] 5.3 Disable old-result export synchronously on parameter/input invalidation, including debounce cancellation; verify unchanged current requests can still be deduplicated.
- [x] 5.4 Remove decimal rounding from distinct-feature checks; verify small float64 patterns remain distinct and degenerate fits do not produce empty states.
- [x] 5.5 Render all state matrices on a labeled absolute 0–1 color scale; verify two different absolute weights render different colors across states.
- [x] 5.6 Verify nonzero interval offsets and reordered channels, run focused backend/desktop checks and scoped specification/size/diff gates, and record the remaining real-recording/manual acceptance boundary.
- [x] 5.7 Remove the implicit connectivity amplitude threshold, honor explicit reject intervals in static results, record normalized static preprocessing and quality provenance, and version both connectivity endpoints; verify reject/none/annotate behavior with focused tests.
- [x] 5.8 Declare and test arithmetic frequency-bin averaging for all metrics; update current algorithm docs and validate CSV/API contract compatibility.
