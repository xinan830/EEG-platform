# Tasks

## 1. Dependency & Scientific Engine
- [x] 1.1 Declare `"antropy>=0.2.3"` in `backend/pyproject.toml` and verify `uv lock --check`.
- [x] 1.2 Implement `backend/app/scientific/primitives/entropy_map.py` (`entropy-complexity-v1`) with 10 s window / 5 s step, bad-sample window cutting, PE (`order=3, delay=1`), SE (`1–40 Hz` Welch Shannon entropy), per-channel median/IQR, and cortical-only 2D topomap builder.

## 2. Backend Service & HTTP API
- [x] 2.1 Add `backend/app/models/entropy.py`, `backend/app/services/analysis/entropy_service.py` (with bounded cache & recording invalidation), `backend/app/api/entropy.py` (`POST /api/recordings/{recording_id}/entropy/analyze`), and wire into `backend/app/main.py`.

## 3. Desktop Review Panel
- [x] 3.1 Add `EntropyContracts.cs`, `IEntropyClient.cs`, `HttpAlgorithmClient.Entropy.cs`, `EntropyTopomapControl.cs`, `EntropyReviewAnalysisViewModel.cs`, `RecordingReviewViewModel.Entropy.cs`, and `EntropyReviewAnalysisPanel.xaml` + `.xaml.cs`.
- [x] 3.2 Register `review.entropy` in toolbar, `RecordingReviewView.xaml`, `ReviewAnalysisPanelKind`, `ReviewAnalysisCardViewModel`, and navigation/layout partial classes.

## 4. Verification
- [x] 4.1 Verify PE against `antropy` / SE against independent Shannon reference, plus periodic/noise/flat/bad-segment/Nyquist/short-recording/non-cortical-exclusion cases and WPF panel/CSV tests.

## 5. Review findings: channel-scoped rejection
- [x] 5.1 Carry channel-specific bad intervals separately from global intervals into the scientific engine; invalidate v1 results with `entropy-complexity-v2-channel-quality`.
- [x] 5.2 Verify isolated-channel artifacts, global/auxiliary intervals, non-finite samples, absolute-time clipping and unchanged input/channel order.
