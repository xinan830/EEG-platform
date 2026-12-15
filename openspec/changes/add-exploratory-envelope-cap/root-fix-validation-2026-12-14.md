# Phase 6A CAP root-fix verification — 2026-12-14

Scope: implementation-review corrections for `add-exploratory-envelope-cap`.
The working tree also contains Gaussian-HMM development; this record makes no
acceptance or completion claim for Phase 6B.

## Corrections and evidence

1. **Recorded electrode geometry.** `EnvelopeCapService` obtains geometry from
   `analysis_signal_provenance`, rather than a nonexistent `RecordingSummary`
   attribute. Recorded coordinates are projected by the existing recording
   projection. An incomplete recorded array cannot be filled with standard
   montage coordinates. The response records geometry and coordinate source;
   the standard montage name is recorded only when that fallback is used.
   Service tests use an actual `RecordingSummary`, custom head-frame coordinates
   in meters, and prohibit standard lookup, including with a missing site.
2. **Immediate desktop invalidation.** Parameter changes, including random seed,
   invalidate export before debounce or registration awaits. Shared-input
   invalidation also blocks export synchronously. Exact-request deduplication and
   force-refresh intent remain supported. The fake HTTP client deliberately
   returns a response after cancellation to verify revision/token guards, rather
   than merely letting cancellation prevent delivery. Panel closure is covered.
3. **Operation-level admission and cancellation.** Preprocessing, envelope filter,
   Hilbert extraction, geometry preparation, independent KMeans fits, and
   silhouette evaluation acquire separate batch leases. Every fit, including
   stability repeats, checks cancellation before and after execution. Cache
   publication checks cancellation after snapshot copying and retains its
   generation guard. Tests cancel during primary/candidate/first and last
   stability fits and during cache copying; no admission is leaked or canceled
   result published. A real waiting interactive worker is admitted between fits.
4. **State numbering under ties.** Order is descending occupancy, ascending mean
   raw amplitude, lexicographic raw centroid in declared channel order, then
   first member index. Permuting arbitrary KMeans IDs preserves state labels,
   patterns and transitions, including equal occupancy/amplitude cases.
5. **Dual-scale patterns.** Both fit modes provide raw µV patterns and descriptive
   z patterns relative to selected valid bins. `raw_uv` still fits raw features;
   it does not fit the descriptive z matrix. Constant-channel z values remain
   null, with means/stds/excluded indices recorded for interpretation.

Spatial rendering now belongs to `envelope_cap_topomap.py`; execution control
belongs to `envelope_cap_execution.py`. Existing clustering imports are retained
for current scientific-facade and HMM consumers. This is an internal split with
no endpoint, request-shape, or response-shape change.

## Verification

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_envelope_cap.py backend/tests/test_envelope_cap_correctness.py backend/tests/test_envelope_cap_service_correctness.py -q --tb=short
```

Result: **17 passed**, 14.49 s. Existing dependency deprecation/future warnings
were emitted. After the final geometry-lease/provenance adjustments, only the
four service regressions were rerun: **4 passed**, 7.64 s (a subset of the 17).

```powershell
dotnet test desktop-client/BrainPlatform.Desktop.Tests/BrainPlatform.Desktop.Tests.csproj -c Release --no-restore --filter 'FullyQualifiedName~EnvelopeCap' --logger 'console;verbosity=minimal'
```

Result: **2 passed, 0 failed**, Release build succeeded; test execution 372 ms.
Existing unrelated compiler/analyzer warnings were emitted.

```powershell
openspec validate add-exploratory-envelope-cap --strict --no-interactive
.\backend\.venv\Scripts\python.exe backend/scripts/check_file_sizes.py
git diff --check
```

All passed. Diff checking emitted LF/CRLF notices. New CAP source/test whitespace
is checked separately because `git diff --check` does not inspect untracked files.

## Scientific and acceptance limits

- Backend input remains float64 V with `(samples, channels)`; envelopes remain
  µV. Declared column order and absolute recording/sample times are preserved.
- A parity test exercises nonzero start 3.003 s at 200 Hz (sample 601), reordered
  channels, and a rejected gap. Envelope arrays are exactly equal (including
  unavailable NaNs), with identical bin records and valid runs, with and without
  operation admission. Filter/Hilbert formulas and segment boundaries are unchanged.
- Native filtering/Hilbert/KMeans calls remain indivisible; cancellation is
  cooperative at operation boundaries. This is not an immediate native interrupt
  or a measured performance-speedup claim.
- Stable numbering under cluster-ID permutation does not guarantee identical
  partitions across seeds. CAP remains an exploratory analysis, not a clinical
  interpretation or a claim of equivalence to a literature-specific method.
- No new full-suite run, real-recording run, or interactive WPF manual acceptance
  was performed in this correction pass. **Task 4.3 remains open**: representative
  recording/API/Review-panel acceptance and CSV fidelity must precede archival.
