# Research-stage real-recording HTTP replay — 2026-12-14

## Scope and input

The authorized local WPF recording contains 149,982 samples at 1,000 Hz
(149.982 seconds), 21 acquisition montage outputs and 19 eligible cortical
channels. The two mastoid outputs are excluded from cortical analysis. The
source sample SHA-256 is
`55a394c5723ad50ac8ba1afe63c23ee28bdd9dbd71c41edb26e54a3eb3a421b2`.
All six original files were hashed before/after; none changed.

The replay uses a separate SQLite catalog and ignored `.artifacts` output.
REF is the recorded acquisition snapshot. AVG is an explicit test snapshot
averaging all 21 acquisition outputs, not a change to the user's WPF selection
or historical configuration. Its sample/channel projection was independently
checked against REF minus the across-channel mean. The maximum difference was
1.39e-17 V, within a float64 summation bound derived from source magnitude and
channel count; the initial fixed 1e-18 V harness assertion was too strict for
the source's large DC offsets and was corrected before replay.

Signals stay float64 V; envelopes/emissions are µV/µV², entropy/connectivity/PAC
are dimensionless, times are recording-absolute seconds. Baseline means enhanced
rejection/removal disabled, **with 1–50 Hz and 50 Hz notch still applied**. It
does not mean unfiltered raw EEG. Automatic rejection uses the request defaults
(300 µV peak-to-peak, 0.5 s window, muscle z=4). The AVG ICA scenario uses the
model's suggested exclusions in a simulated review decision in the test catalog,
not a human confirmation or a change to the user's saved preprocessing.

Python 3.12.0; NumPy 2.5.5, SciPy 1.18.1, MNE 1.13.2, scikit-learn 1.10.0,
AntroPy 0.2.3, mne-icalabel 0.10.0, ONNX Runtime 1.32.0, hmmlearn 0.3.3.
The actual Windows `_hmmc.cp312-win_amd64.pyd` loaded. No interpreter or dependency
upgrade occurred. Git base: `9b14be8cf9fa26a3d2bed21addf307e881ffb592`, with
uncommitted implementation/root fixes and the audit corrections described here.

## Execution and actual results

Entry point:

```powershell
.\backend\.venv\Scripts\python.exe backend/scripts/validate_research_recording.py 'D:\AI\Data\实验\recordings\20261001-165105_8e0c630a60d14913ae9f5c60d7b23edf' --output '.artifacts/research-phase-validation/<new-run-directory>'
```

The corrected replay is retained as `20261214-run3/report.json` and individual
HTTP response JSONs. Initial `run1` failures remain preserved. A setup-only
`run2` failed the overly strict projection assertion; it did not run analyses.

Run3 executed **49 HTTP cases**: 28 computed analysis results, 10 successful
setup/review/preview requests, 10 explicit quality-unavailable responses, and
one full-covariance capacity rejection. The harness initially expected 200 for
the latter and recorded one failed expectation. Its actual stable error is
`INSUFFICIENT_OBSERVATIONS_FOR_COVARIANCE`, not a numerical/runtime crash.
The replay utility now recognizes that declared capacity gate and includes
the K=2 case; that final utility revision was not rerun as another entire batch.

Supplementary real HTTP calls produced the K=2 full-covariance result and three
fresh-service deterministic repeats (HMM/CAP/wPLI). Two additional HTTP checks
verified missing ICA confirmation and mismatched decisions return the exact 409
codes. Thus **55 corrected/supplementary HTTP cases** were exercised: 32 computed
results, 10 setup successes, 10 quality unavailabilities, one capacity rejection
and two ICA authorization rejections. This count excludes the initial failing
run and the initial exploratory exact-float comparison described below.

### Phase 1 — ICA/ICLabel

- REF: Extended Infomax converged in 125 iterations, 20 components. ICLabel
  correctly reports `fallback_eog_ecg / non_average_reference_montage`, no suggested
  exclusions; this is not an ICLabel neural classification success under REF.
- AVG: converged in 129 iterations, 20 components, ICLabel `ready`. Suggested
  zero-based components 4 and 7 are `eye blink`, reported confidence 0.9999 and
  0.8247. These are model outputs, not measured classification accuracy.
- Review-decision save/reopen and paired preview endpoints returned 200. A fresh
  process loaded the saved model and applied the same choice at full sample rate.
  Shape, channel order and finite outputs remained aligned. Full-recording RMS
  correction at Fp1/Fp2 was 5.697/6.998 µV; a correction magnitude alone does not
  prove that physiological EEG was preserved.
- Unconfirmed and mismatched requests returned 409 `ICA_REVIEW_REQUIRED` and
  `ICA_REVIEW_DECISION_MISMATCH`. No source catalog decision was changed.

### Phases 2, 4, 5, 6 — baseline and ICA comparison

Times below are local HTTP wall times including serialization, with the shared
preparation cache already populated by preceding inspection; they are not cold
startup or WPF click-to-display timings.

| Algorithm | REF baseline | AVG baseline | AVG + simulated ICA |
| --- | ---: | ---: | ---: |
| Entropy | 0.249 s | 0.256 s | 0.844 s |
| PAC | 23.490 s | 24.228 s | 24.280 s |
| Dynamic wPLI | 0.459 s | 0.458 s | 0.465 s |
| Dynamic PLV | 0.450 s | 0.489 s | 0.473 s |
| Dynamic coherence | 0.452 s | 0.488 s | 0.491 s |
| Envelope CAP | 1.277 s | 1.254 s | 1.289 s |
| Gaussian-HMM | 2.568 s | 1.997 s | 2.676 s |

Entropy: 19/19 cortical channels have both valid metrics. Across-channel means
of channel-window medians are respectively:

| Configuration | Normalized permutation entropy | Normalized spectral entropy |
| --- | ---: | ---: |
| REF baseline | 0.522027 | 0.766280 |
| AVG baseline | 0.524867 | 0.779045 |
| AVG + ICA | 0.521560 | 0.785843 |

PAC uses **a 3×3 frequency grid**, phase 4/6/8 Hz and amplitude 20/28/36 Hz,
18 phase bins, 200 circular-shift surrogates, seed 42 and BH-FDR 0.05, across
all 19 cortical channels. This is not the larger default grid or an exhaustive
frequency search. All three above configurations have 171/171 valid/tested cells,
**zero FDR-significant cells**. Peak-histogram MI was independently recomputed
and q values matched SciPy's independent BH implementation within 1e-13 relative
tolerance. Rejection mode has 126 effect-available and 108 tested cells per
reference; unavailable inference remains null and explicit.

Dynamic connectivity: all three metrics produced 28 valid 10 s windows at 5 s
step, K=4. The last full window is 135–145 s; the 4.982 s tail is not padded into
a fabricated full window. State occupancy is normalized over the accepted grid.
Window accounting, null labels on bad rows, transition row sums and scalar bounds
were checked. Mean five-seed ARIs:

| Metric | REF | AVG | AVG + ICA |
| --- | ---: | ---: | ---: |
| wPLI | 0.325862 | 0.624110 | 0.578465 |
| PLV | 0.762361 | 0.416971 | 0.405761 |
| coherence | 0.547018 | 0.570052 | 0.975038 |

These are not uniformly stable network states. For AVG baseline wPLI, K=4
silhouette is 0.125033 versus 0.172664 at K=2. A successful K=4 computation is
not evidence that four physiological states exist in this short recording.

CAP/HMM: 1,489 accepted 100 ms bins, 148.9 s accepted duration, with filter-edge
bins explicitly unavailable and the final incomplete bin omitted. CAP mean ARI:
0.905511 / 0.993751 / 0.998268 (REF/AVG/AVG+ICA). HMM mean ARI:
0.990679 / 1.000000 / 1.000000. All five HMM restarts converged; chosen models
used 142 / 60 / 40 iterations. AVG baseline HMM state occupancy:
35.393%, 29.550%, 19.678%, 15.379%; after ICA:
32.707%, 31.229%, 19.543%, 16.521%. State numbers are data-driven within each
fit and must not be interpreted as matched physiological classes across fits.

Additional branches: raw-µV diagonal and spherical HMM succeeded; K=4 full
covariance correctly rejected 1,489 bins versus the 2,553-bin (3×851 parameters)
minimum. Explicit K=2 full covariance succeeded in 89 iterations with all five
restarts converged (421 parameters, mean ARI 0.886992). CAP GFP-quantile selection
produced 298 accepted bins and mean ARI 0.869983.

Fresh-process repeats retained identical HMM/CAP/wPLI state sequences and
scientific provenance. An initial strict floating `==` HMM comparison failed
despite identical labels/counts: likelihood differed by 2.58e-10, emission means
by at most 2.15e-12 µV and variances by 7.85e-12 µV². This is recorded rather than
claimed bitwise reproducibility. Follow-up scientific comparisons used explicit
rtol=atol=1e-10 for floating fields and exact discrete fields; all passed. The
three final repeats happened to have identical floating results as well.

### Initial strict-rejection discrepancy — reproduced and fixed 2026-12-15

The initial replay exposed a real inconsistency: artifact inspection measured
amplitude on its filtered signal, while strict PAC/dynamic/CAP/HMM preparation
measured 300 µV peak-to-peak on raw broadband samples. Slow drift and energy
outside the analysis band caused several AVG cortical channels to be rejected
throughout the full interval. This made the strict union clean ratio zero even
though inspection reported 99.2659% clean.

The root fix separates detector inputs: amplitude PTP now uses the finite-run
0.5–45 Hz inspection signal (Nyquist-limited), while MNE muscle z-score remains
on broadband source samples. The resulting mask is still applied to the source
before final analysis filtering, preserving gap isolation. `ARTIFACT_DETECTION_VERSION`
was advanced to invalidate old QC/preparation/ICA identities.

Post-fix replay command:

```powershell
.\backend\.venv\Scripts\python.exe backend/scripts/validate_research_recording.py 'D:\AI\Data\实验\recordings\20261001-165105_8e0c630a60d14913ae9f5c60d7b23edf' --output 'backend/.tmp/research-validation-20261001-rootfix'
```

It completed **50/50 checks, 0 failed**, with 39 computed responses and no
quality-unavailable scenarios; the source files remained unchanged. Ordinary
inspection clean ratios remained 98.8665% REF and 99.2659% AVG. In AVG strict
rejection, dynamic connectivity retained 26/28 windows (92.86%); CAP and HMM
each retained 1,468/1,499 bins (97.93%). Their five-seed mean ARIs were wPLI
0.435, PLV 0.376 and coherence 0.551; CAP 1.000 and HMM 0.989. REF strict
rejection also computed: dynamic wPLI 26/28 windows, CAP/HMM 1,455/1,499 bins.
These values show restored availability, not proof that four states are
physiologically true. Dynamic clustering remains seed-sensitive on this short
recording. No threshold was loosened to make the data pass.

Focused regression suite: **100 passed** (detector, PAC, dynamic connectivity,
CAP and HMM correctness/service tests). The slow-drift regression was first run
against the old implementation and failed with only 4.4% clean samples; it now
passes above 95% clean. Manual masking and rolling-window detector tests pass.

## Discovered integration defect and correction

Initial real-data entropy/PAC routes returned 500 after calculation because audit
calls supplied an invalid third positional argument. Both now pass request id,
explicit recording_id and parameters to the real AuditService. The corrected
replay persisted five entropy and five PAC events with proper correlation.
Existing API fixtures now use real SQLite auditing instead of unconstrained stubs.

Targeted command:

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_entropy_complexity_map.py::test_entropy_http_api_excludes_non_cortical_and_preserves_provenance backend/tests/test_pac_tort_mi.py::test_pac_bad_segment_cutting_and_http_api_provenance -q --tb=short
```

Result: **2 passed**, 7.55 s; existing framework/MNE deprecation warnings remain.
Scoped strict OpenSpec and code-size checks passed. No full test suite was run.

## Remaining stage boundaries

- Phase 0: installed imports/native execution verified; no clean reinstall,
  Python 3.10/3.11 execution or actual frozen release build performed.
- Phase 3: gate returns `SOURCE_MODEL_ASSETS_UNAVAILABLE`, available=false.
  There is no source solver or real EEG source localization result.
- Phase 5/6: backend real-recording evidence added. Manual WPF interaction,
  rendered/CSV end-to-end acceptance and HMM frozen build gate remain unchecked.
- The strict and ordinary automatic QC paths now use the same amplitude signal
  band semantics; muscle remains broadband by design. Their exact masks can
  still differ at filter edges and require their own provenance in future UI
  comparisons.
- No recording, raw waveform, private catalog, review decision or generated
  artifact was added to Git. No commit/push/archive was performed.
