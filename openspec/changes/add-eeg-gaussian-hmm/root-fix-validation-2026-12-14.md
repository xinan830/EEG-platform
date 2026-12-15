# Gaussian-HMM root-fix verification — 2026-12-14

This closes the code/contract corrections in `implementation-review-2026-12-14.md`.
It does not establish clinical validity, real-recording/manual acceptance or
successful frozen delivery. The current, unreleased `eeg-gaussian-hmm-v1` has one
corrected result contract; no alternate legacy solver or reader was added.

## Corrected behavior

| Review finding | Correction and verification |
| --- | --- |
| Iteration budget mistaken for convergence | Validate finite likelihood history, last improvement below tolerance, no material historical/final-score decrease and valid parameters. Exhaustion alone fails, while a real plateau on the last iteration passes. The original 500-bin, 3-channel, K=3, 50-iteration probe now fails acceptance. |
| Empirical statistics called model emissions; fabricated empty-state zeros | Read fitted means/covariance diagonals, inverse-transform physical units, and preserve actual emission parameters even when Viterbi occupancy is zero. Constant channels are explicitly excluded with null emissions. Python models, C# contracts, drawing and CSV use those semantics together. |
| Recorded coordinates ignored | Read geometry from analysis provenance, project through the existing recording-coordinate function, prevent template mixing, record coordinate source/exact standard montage, and include geometry in cache identity. Custom and incomplete recording arrays are tested. |
| Delayed/missing desktop invalidation | Block export synchronously before debounce/registration/shared-input cancellation. Observe random seed and provide its control. Preserve unchanged-request reuse and force intent. Tests deliver superseded responses despite cancellation and after panel closure. |
| Canceled final fit still returned/cached | Check at EM report boundaries and before/after fit/decode and cache copying, on hit returns and before publication. Tests cover the final restart, snapshot copy, hit copy and generation invalidation during copying. |
| Latent ID breaks tied labels | Order by occupied-bin content/first member and model/posterior content for unused states. No raw ID tie-break. Exact indistinguishable keys explicitly fail unique numbering. Regression permutes latent IDs with equal occupancy/amplitude and compares labels, emissions, posteriors and both transition matrices. |
| Raw fit omits z patterns | Both modes return fitted µV means, descriptive z means, retained-bin scaling statistics and excluded-channel metadata. Tests verify diagonal, spherical and full covariance projections for both scales. |
| Whole analysis holds compute admission | CAP and HMM share `EnvelopeAnalysisExecutionControl` in `envelope_execution.py`. Preprocessing, filter/Hilbert, geometry, model fits, decoding and map rendering have independent leases. A real queued interactive worker acquires between fitting and decoding. Envelope numerical values and clean-run boundaries are unchanged. |
| Packaging gate falsely completed/inconsistent | Separate completed source-dependency audit from unchecked frozen build task 0.3. The canonical release script explicitly includes the native extension/distribution metadata and checks the extension before its existing health check. Include the installed distribution's original license in the delivered notice bundle. Actual frozen execution remains unverified. |

Scientific responsibilities are separated into fitting/validation,
result types, emission presentation and orchestration. HMM source files remain
below 400 lines; the service is 360 lines. Public emission arrays now allow null
for excluded channels. The synchronized C# consumer preserves null and writes
empty CSV fields, with the exclusion reason in provenance.

During the required facade check, an existing direct entropy primitive import
failed the repository gate. It was redirected through the scientific facade,
with exports added and entropy regressions passed. Entropy formulas were unchanged.

## Targeted verification

No full backend or desktop suite was run. **52 distinct backend tests passed**:
HMM 27, CAP 17, entropy 7, and the service scientific-facade architecture check 1.

The actual commands were:

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_gaussian_hmm.py backend/tests/test_gaussian_hmm_correctness.py -q --tb=short
```

18 passed in 8.23 s before adding the final three real Markov recovery cases.

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_gaussian_hmm_service_correctness.py backend/tests/test_envelope_cap.py backend/tests/test_envelope_cap_correctness.py backend/tests/test_envelope_cap_service_correctness.py backend/tests/test_algorithm_runtime_architecture.py::test_services_use_scientific_package_facades_not_concrete_modules -q --tb=short
```

23 passed; the one facade check initially failed on the existing entropy import.
It was corrected and rerun with the affected entropy tests:

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_algorithm_runtime_architecture.py::test_services_use_scientific_package_facades_not_concrete_modules backend/tests/test_entropy_complexity_map.py -q --tb=short
```

8 passed in 6.74 s. The final real-model cases were run separately:

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_gaussian_hmm_correctness.py -k real_gaussian_markov_recovery -q --tb=short
```

3 passed in 6.58 s. These generate an 800-bin known Markov Gaussian envelope
sequence, fit actual diag/spherical/full models, recover means within 0.08 µV,
exclude a constant channel and verify exactly 797 within-run transitions across
two kept sequences with a rejected bin. They are synthetic scientific tests,
not real-recording evidence.

```powershell
dotnet test desktop-client/BrainPlatform.Desktop.Tests/BrainPlatform.Desktop.Tests.csproj -c Release --no-restore --filter 'FullyQualifiedName~GaussianHmm|FullyQualifiedName~EnvelopeCap' --logger 'console;verbosity=minimal'
```

Release build succeeded, **5 passed, 0 failed**, test execution 641 ms
(HMM 3 and CAP 2). Nullable emission JSON/CSV and real late-delivery behavior
are covered. This does not substitute for interactive WPF acceptance.

Additional checks passed:

- Strict OpenSpec validation for HMM and CAP. Initial long-requirement warnings
  in the HMM delta were corrected before final strict validation.
- `uv lock --project backend --check` (95 packages; no dependency upgrades).
- `backend/scripts/check_file_sizes.py` (existing registered warnings only).
- PowerShell AST parsing of `build_release.ps1`; this checks syntax, not execution.
- `git diff --check`, plus an explicit whitespace scan over new source/test/spec
  files because ordinary Git diff does not inspect untracked files.

Existing dependency warnings remain, including hmmlearn's NumPy shape-assignment
deprecation and rejected-fit invalid-divide warnings, framework deprecations and
the MNE standard-montage notice. No warning-free dependency or frozen compatibility
claim is made.

## Remaining delivery gates

- **0.3:** Actual frozen backend built with `build_release.ps1`, native import
  and `/api/health` verification before merge/release acceptance.
- **4.3:** Authorized representative recording end-to-end, interactive Review
  panel review, time/gap/map verification and CSV fidelity. Phase 6A manual
  acceptance/archival is also still pending.

Both remain unchecked. This correction pass does not archive a change, stage
files, commit, push or start another roadmap phase.
