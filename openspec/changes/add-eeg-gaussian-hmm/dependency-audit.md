# Phase 6B Dependency Audit: `hmmlearn`

- **Date**: 2026-12-14
- **Package**: `hmmlearn==0.3.3` (declared in `backend/pyproject.toml` as `hmmlearn>=0.3.3`)
- **Environment**: Windows x64, Python 3.12.0 (`requires-python = ">=3.10,<3.13"` preserved)
- **Lock Verification**: `uv lock` resolved 95 packages, adding only `hmmlearn v0.3.3` without altering any existing locked scientific dependency (`numpy 2.5.5`, `scipy 1.18.1`, `scikit-learn 1.10.0`, `mne`, `yasa`, `specparam`, `antropy`). `uv lock --check` passed.
- **License**: BSD-3-Clause (standard `hmmlearn` upstream license).
- **Runtime Smoke Check**: `from hmmlearn.hmm import GaussianHMM` succeeded under Python 3.12.0 (`hmmlearn.__version__ == "0.3.3"`).
- **Packaging Status — NOT VERIFIED**: The canonical build is `build_release.ps1`; `backend/brain_backend.spec` is not maintained. The build explicitly includes `hmmlearn._hmmc` and distribution metadata and checks for the packaged native extension before its existing backend health check. The original audit did not run this frozen build; task 0.3 remains open and is required before merge/release acceptance. Source imports and automated source tests cannot close it.
- **License delivery**: The installed distribution's exact `LICENSE.txt` is included in `backend/app/THIRD_PARTY_NOTICES.txt`, Section 7; `--copy-metadata hmmlearn` also retains its distribution metadata in the frozen artifact.
