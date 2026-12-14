# Tasks

## 1. Asset, coordinate, and license feasibility review
- [x] 1.1 Inspect `backend/app/assets/topomap_3d/`, `backend/app/THIRD_PARTY_NOTICES.txt`, and local MNE `fsaverage` cache sizes/files; document findings and halting decision in `feasibility-review.md`.

## 2. Offline asset gate implementation
- [x] 2.1 Implement `backend/app/scientific/primitives/source_localization_gate.py` (`template-source-gate-v2`) verifying explicit local BEM/source-space/trans/manifest assets without network access.
- [x] 2.2 Verify structured `SOURCE_MODEL_ASSETS_UNAVAILABLE` and boundary metadata in `backend/tests/test_source_localization_gate.py`.

## 3. Separate asset inspection from scientific authorization
- [x] 3.1 Return asset verification separately from solver availability; keep execution unavailable until a future reviewed model, license/geometry and simulation contract exists; verify arbitrary hash-matching files cannot authorize solving.
