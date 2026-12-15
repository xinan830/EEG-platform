# Phase 6B implementation review — 2026-12-14

## Result

The implementation is present, but the hard-convergence and model-emission
claims are not established by the existing tests. Corrections are required
before scientific acceptance. This review changes no production code and does
not mark any implementation or manual acceptance task complete.

## Confirmed findings

### 1. P1 — Iteration exhaustion is accepted as convergence

Location: `backend/app/scientific/primitives/gaussian_hmm.py:101`.

`_validate_converged_hmm` relies on `monitor_.converged`. In the installed
`hmmlearn==0.3.3`, `ConvergenceMonitor.converged` returns true when
`iter == n_iter`, irrespective of the final likelihood improvement. It also
accepts a negative improvement below tolerance. Application validation does not
distinguish these stop reasons; the response builder always publishes
`converged=True` for an accepted result.

Actual fit probe: `default_rng(0).normal(size=(500, 3)) + 5`, K=3, diag,
seed=17, n_iter=50, tol=1e-10, min_covar=.001. The application accepted the
fit at iteration 50 with final recorded likelihood improvement approximately
**0.0442279756376**, far above tolerance. Two other data seeds also exhausted
50 iterations with improvements .08857 and .02940 and were accepted.

Required correction: define application convergence from finite likelihood
history and a documented improvement/decrease tolerance; distinguish budget
exhaustion from actual convergence, including genuine convergence on the final
iteration. Exercise the real validator, rather than stubbing the entire fit
function to return None.

### 2. P1 — Emission fields contain hard-decoded sample statistics

Location: `gaussian_hmm.py:289–308`.

`emission_mean_uv` and `emission_var_uv2` are computed using the mean/variance
of observations assigned by Viterbi. They are not the fitted `means_` and
covariance diagonals, although the API, plots and CSV call them emissions.
The UI therefore presents statistics from a hard partition as model parameters.

For the real engine run above (one restart, raw_uv, no candidate K), comparison
to the corresponding fitted state parameters after identical relabeling gives:

- Maximum absolute mean discrepancy: **0.259487851953 µV**.
- Maximum absolute marginal-variance discrepancy: **0.533024815044 µV²**.

The implementation also fills an unused Viterbi state's pattern and variance
with zero. A controlled two-state decoder with all labels assigned to one
state reproduced `bin_count=0`, mean `[0,0,0]`, variance `[0,0,0]` for the
other state. These are invented measurements, not an unavailable empirical
summary or that state's nonzero model emissions.

Required correction: report actual fitted emissions, correctly inverse-transform
z-score means/covariances and restore excluded-channel semantics. If empirical
decoded summaries are needed, label them separately. Explicitly represent an
unused decoded state without manufacturing zero amplitudes or zero uncertainty.

### 3. P1 — Recording coordinates are silently ignored

Location: `backend/app/services/analysis/gaussian_hmm_service.py:306`.

Geometry is read from `getattr(target_recording, "electrode_geometry", None)`.
The actual `RecordingSummary` has no such attribute. Recording geometry is in
`analysis_signal_provenance`.

Reused the CAP service regression's real `RecordingSummary` and custom,
head-frame, meter-unit geometry with the HMM service: recorded geometry was
present in provenance, but standard-coordinate lookup was called. The response
did not record coordinate source. This repeats the CAP defect already fixed in
Phase 6A and can produce a map at different electrode positions from the data.

Required correction: read authoritative recording provenance; preserve it in
the response/exports; do not fill incomplete recorded geometry with template
positions.

### 4. P1 — Desktop invalidation is delayed and misses random seed

Location: `RecordingReviewViewModel.GaussianHmm.cs:42–70,112–168`.

For an idle panel holding results, the parameter handler starts a refresh which
awaits the 180 ms debounce and possibly recording registration before calling
`MarkStale`. Existing export stays enabled during this interval. The common
cancel helper increments the revision and cancels work without invalidating
existing results. `RandomSeed` is a property used in requests but is absent from
the observed parameter list.

Required correction: invalidate synchronously before awaits/cancellation
callbacks, observe all request parameters, and preserve exact-request reuse
and forced pending refresh behavior. The existing fake client's
`PendingGate.Task.WaitAsync(cancellationToken)` does not test actual delivery
after cancellation; use a fake that can deliberately ignore cancellation.

### 5. P1 — Cancellation after the final fit is ignored and cached

Location: `gaussian_hmm.py:222–241,339`; service `:345–369`.

Cancellation is checked before restarts/candidate fits, but not after the final
fit, before decoding/response return, or before cache publication. With
`restart_count=1` and `compute_candidate_k=False`, setting cancellation during
the actual final fit returned a successful response and wrote **one cache
entry**. The coordinator's active count returned to zero, so this is a missing
cancel boundary, not a leaked lease.

Required correction: check before and after expensive operations and before
cache publication/return, including cache-hit returns and copying. Retain the
existing generation guard; it addresses a different invalidation race.

### 6. P2 — Tied states still depend on arbitrary latent IDs

Location: `gaussian_hmm.py:244–251`.

Ordering is `(-occupancy, mean_envelope, cid)`. Equal occupancy and mean leave
the original latent ID as tie-break. A controlled raw-ID permutation over
alternating `[1,5,2]` and `[5,1,2]` patterns changed the returned labels and
first state pattern. This violates the declared permutation-invariance
requirement; trying two random seeds on an easily separated example is not a
test of raw latent-ID permutation.

Required correction: use content-based tie-breaks and consistently permute
all model parameters, labels, posteriors and transitions.

### 7. P2 — Raw-amplitude mode omits promised z emission summaries

Location: `gaussian_hmm.py:205–212,291–293,359–367`.

In `raw_uv`, `z_matrix` stays None; every `emission_mean_z` entry and scaling
mean/std metadata is null, including nonconstant channels. An actual raw-mode
fit reproduced this. Design goals promise both µV and z patterns.

Required correction: distinguish fit scale from descriptive output scale;
always record the scaling basis and provide defined z summaries for varying
channels. Constant/excluded channels must have explicit unavailable semantics.

### 8. P2 — Batch admission is held across the complete analysis

Location: `gaussian_hmm_service.py:174–335`.

One batch lease covers preprocessing, filtering/Hilbert, all restarts and
candidate-K fits. Independent fits cannot yield to a queued interactive request
when scientific capacity is exhausted. The CAP fix supplies operation admission,
but this service does not pass that callback into envelope extraction and its
HMM primitive has no operation-admission callback.

Required correction: release and reacquire between independent operations;
keep native-operation boundaries and gap isolation unchanged. No runtime
speedup or worst-case cancellation latency was measured in this review.

### 9. P2 — Packaging prerequisite and completion record disagree

`design.md` requires a frozen backend import/health check before solver merge;
`tasks.md:0.2` is checked while explicitly deferring that check to release.
The design and audit still refer to `backend/brain_backend.spec`, which does not
exist in this checkout. The canonical release build is `build_release.ps1`.

Required correction: align the approved delivery gate, actual build path,
evidence and checklist. A source-environment import is not a frozen-build test.
Manual real-recording acceptance `4.3` correctly remains open.

## Verification performed

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_gaussian_hmm.py -q --tb=short
```

Result: **3 passed, 737 warnings, 7.58 s**. Warnings include 732 installed
hmmlearn/NumPy shape-assignment deprecations, two invalid-divide runtime warnings,
and existing framework/montage warnings. Deprecation counts alone do not prove
incorrect results, but should not be described as a warning-free compatibility
verification.

Additional small probes exercised the actual convergence validator, actual
engine output versus captured fitted parameters, recorded-geometry resolution,
and cancellation during the real final fit. Controlled decoder probes isolated
latent-ID ties and empty-state handling. No full suite, WPF rerun, frozen build
or representative recording/manual desktop acceptance was performed.

Valid implementation choices retained by this review: passing `lengths` through
fit/predict/posterior, computing empirical transitions within kept runs, the
explicit observation-space/non-TDE-HMM model family, the stated free-parameter
count formulas, and generation-guarded deep-copy cache isolation. These do not
remove the defects above or establish physiological validity on real recordings.
