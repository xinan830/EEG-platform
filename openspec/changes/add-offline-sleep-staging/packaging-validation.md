# Frozen backend packaging validation

Date: 2026-12-14\
Environment: Windows x64, Python 3.12.0, PyInstaller 6.22.3, SciPy 1.18.1.

## Result

- Built an isolated `onedir` backend under `backend/.tmp/phase0-bundle-verify-20261214-d`; no release output or source recording was overwritten.
- Frozen backend size: 495,049,602 bytes (472.11 MiB).
- Removed broad `--collect-submodules scipy`. The targeted PyInstaller hook collects only `scipy.stats._distn_infrastructure` as Python source to avoid the Python 3.12.0 bytecode rewrite failure.
- Confirmed the bundle contains `_internal/scipy/stats/_distn_infrastructure.py`, all four YASA LightGBM classifiers, `ICLabelNet.onnx`, ONNX Runtime's Python extension and provider DLL, and `lib_lightgbm.dll`.
- Started the frozen executable with `BRAIN_BACKEND_PORT=18137`; `GET /api/health` returned HTTP 200 with `{"status":"ok","service":"brain-platform-backend"}`. This exercises frozen application startup, including the SciPy import that previously failed.
- The first bundled inference exposed a missing YASA transitive data asset (`lspopt/data/c.npy`) and returned `SLEEP_STAGING_ENGINE_UNAVAILABLE`. Added `--collect-data lspopt`, rebuilt in a new isolated directory, and reran the same probe successfully while network access was unavailable.
- Registered an anonymous synthetic WPF recording (300 s, 100 Hz; C4 EEG plus Fp1 EOG proxy) and called the frozen backend sleep-staging endpoint. It returned 10 epochs, stage probability keys `W/N1/N2/N3/R`, classifier `clf_eeg+eog_lgb_0.5.0.joblib`, modality `eeg_eog_proxy`, and a 0.0 s trailing remainder.
- The third-party notices are present in the application package at `backend/app/THIRD_PARTY_NOTICES.txt` and at the repository root; their content was not changed in this fix.
- `build_release.ps1` parsed successfully and `git diff --check` passed.

## Not covered

The synthetic probe validates the packaged runtime and output contract, not the scientific scoring accuracy of YASA on a labeled clinical hypnogram. Full desktop publication, real WPF/EDF/BDF scenarios, and long-recording timing/memory acceptance remain open under tasks 6.2 and 6.3.
