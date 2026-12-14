# Dependency baseline validation

Date: 2026-12-14\
Interpreter: CPython 3.12.0, Windows x64\
Scope: NumPy/scikit-learn lock refresh; no interpreter or algorithm changes.

## Locked scientific versions

| Package | Python 3.12 lock | Result |
|---|---:|---|
| NumPy | 2.5.5 | Updated from 2.5.4 |
| SciPy | 1.18.1 | Resolver found no newer compatible release |
| MNE | 1.13.2 | Resolver found no newer compatible release |
| scikit-learn | 1.10.0 | Updated from 1.9.1; older Python markers remain 1.7.2 / 1.9.1 |
| AntroPy | 0.2.3 | Resolver found no newer compatible release |
| mne-icalabel | 0.10.0 | Resolver found no newer compatible release |
| specparam | 2.0.0rc7 | Prerelease remains required by current `>=2.0.0rc6` contract; stable replacement not established |
| YASA | 0.7.0 | Kept pinned because its packaged models are part of the released inference contract |

`backend/pyproject.toml` still declares `>=3.10,<3.13`; `.python-version` remains 3.12. `uv lock --check` passes, and the platform-aware lock retains its Python 3.10 and 3.11 entries.

## Validation performed

- `uv sync --project . --locked --python 3.12 --extra dev` in a separate environment: passed; installed NumPy 2.5.5 and scikit-learn 1.10.0 on CPython 3.12.0.
- `python -m pytest -q tests/test_sleep_staging.py::test_real_yasa_endpoint_end_to_end`: **1 passed** (21.49 s). The packaged YASA classifier completed a 10-epoch synthetic end-to-end inference.
- `uv lock --check`: passed.
- Resolver dry-run for SciPy, MNE, AntroPy and mne-icalabel: no lock changes available.

## Windows packaging prerequisites & pinned/prerelease exceptions

Per `build_release.ps1` and `openspec/changes/add-offline-sleep-staging/packaging-validation.md`, frozen Windows x64 packaging requires:
- `backend/pyinstaller_hooks` collecting `_internal/scipy/stats/_distn_infrastructure.py` as Python source (Python 3.12.0 bytecode rewrite workaround).
- `--collect-data lspopt` (`lspopt/data/c.npy` required by YASA).
- Bundled ONNX & classifier assets: `ICLabelNet.onnx`, `onnxruntime_pybind11_state.pyd`, `onnxruntime_providers_shared.dll`, `lib_lightgbm.dll`, the four YASA `.joblib` classifiers (`clf_eeg_lgb_0.5.0.joblib`, `clf_eeg+eog_lgb_0.5.0.joblib`, `clf_eeg+emg_lgb_0.5.0.joblib`, `clf_eeg+eog+emg_lgb_0.5.0.joblib`), and `backend/app/THIRD_PARTY_NOTICES.txt`.

Explicit pinned / prerelease exceptions:
- `specparam==2.0.0rc7`: prerelease exception required by current `>=2.0.0rc6` API contract; not represented as a stable-only release.
- `yasa==0.7.0`: pinned because its packaged LightGBM classifiers and `scikit-learn 0.24.2`-serialized `LabelEncoder` are part of the released sleep-staging contract (`InconsistentVersionWarning` observed under `scikit-learn 1.10.0`).
- `pyedflib==0.1.42`: pinned and enforced by `build_release.ps1` pre-flight check.

## Compatibility caveats and remaining gate

The inference emitted scikit-learn's `InconsistentVersionWarning`: YASA's bundled `LabelEncoder` was serialized with scikit-learn 0.24.2 and was loaded with 1.10.0. The representative inference passed, but this warning means broad model compatibility is not established by that single run. The existing project environment could not be updated in place because a running process held a NumPy DLL; validation therefore used an isolated environment and did not terminate that process.

The `specparam` lock is still a prerelease, so the roadmap's stable-only baseline is not fully met. This remains an explicit dependency exception rather than a claim that every locked package is stable.

## Refreshed Windows frozen backend

- Built the one-folder backend with PyInstaller 6.22.3 using an isolated CPython 3.12.0 environment synchronized by `uv sync --locked --extra dev`; the project dependency lock was not changed for the build tool.
- The build included the required YASA classifiers, ICLabel ONNX model/runtime, LightGBM DLL, lspopt `c.npy`, SciPy `_distn_infrastructure.py` source workaround, and `THIRD_PARTY_NOTICES.txt`.
- Started the produced `brain_backend.exe` from its package directory with a temporary storage root; `GET /api/health` returned HTTP 200.
- The pre-existing `backend/.venv` contains an orphaned `numpy-2.5.4.dist-info` directory without `METADATA` or `RECORD`; this caused PyInstaller's NumPy hook to read a `None` version. The locked build was therefore performed in the clean isolated environment. The orphaned local metadata was left untouched.

The frozen backend build and health check complete task `3.1`. The YASA classifier warning described above remains a compatibility caveat; the packaged asset presence and service startup do not eliminate the `scikit-learn 0.24.2` serialization warning observed during classifier inference.

No real EEG recordings, runtime databases or generated inference artifacts are included in this change.

## Closeout clarification (2026-12-14)

The orphaned local NumPy metadata mentioned above was subsequently moved to the ignored
`backend/.tmp/environment-repair/` backup directory; runtime metadata now reports 2.5.5.
The earlier isolated build evidence remains valid for that dependency-baseline snapshot,
not a claim that the final integrated phase 0–4 package has been rebuilt or exercised.
Python 3.10/3.11 compatibility was checked through lock markers and resolution only;
this report does not claim separate runtime or packaged inference runs on those interpreters.
The specparam prerelease and YASA serialization warning remain explicit exceptions.
