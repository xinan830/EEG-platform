# Tasks

## 1. Scientific PAC engine & OpenSpec freeze
- [x] 1.1 Freeze Tort MI (`n_bins=18`), contiguous-segment filtering/Hilbert, edge trimming, circular-shift surrogates, and BH-FDR family rules in `pac.py` (`pac-tort-mi-v2`).

## 2. Backend service, API, and provenance
- [x] 2.1 Add `backend/app/models/pac.py`, `backend/app/services/analysis/pac_service.py`, `backend/app/api/pac.py`, and wire into `backend/app/main.py`.

## 3. Desktop WPF Review panel
- [x] 3.1 Add `PacContracts.cs`, `IPacClient.cs`, `HttpAlgorithmClient.Pac.cs`, `PacComodulogramControl.cs`, `PacPhaseHistogramControl.cs`, `PacReviewAnalysisViewModel.cs`, `RecordingReviewViewModel.Pac.cs`, `PacReviewAnalysisPanel.xaml` + `.xaml.cs`, and register `review.pac`.

## 4. Verification
- [x] 4.1 Verify Tort MI on coupled vs uncoupled signals, overlapping/Nyquist rejection, bad-segment cutting, BH-FDR monotonicity, HTTP provenance, and WPF panel/CSV tests.

## 5. Correctness and lifecycle remediation
- [x] 5.1 Keep full precision throughout MI, surrogate and BH-FDR; validate finite positive frequencies and expose independent inference status; verify precision and short-segment regressions.
- [x] 5.2 Add explicit clean-segment preprocessing scope, detect exclusions before temporal filtering, preserve finite data around gaps and reject PAC bands affected by preprocessing; verify end-to-end bad-interval contamination and NaN isolation.
- [x] 5.3 Connect HTTP disconnect cancellation and bounded compute admission through preparation and numerical loops; verify cancellation, resource release, and invalidation-safe cache publication.
- [x] 5.4 Fix desktop pending-refresh ownership, keep the analysis family explicit, and export full backend provenance and inference status; verify delayed-response races and CSV reconstruction fields.
- [x] 5.5 Run focused backend and desktop regressions, strict OpenSpec, whitespace and file-size checks; record evidence without claiming clinical validation.
