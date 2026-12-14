# Design

## Context

Repository inspection (`backend/app/assets/topomap_3d/`) confirms that BrainPlatform currently bundles only visual display meshes (`fsaverage_ico5_cortex_v1.npz` in `gnm_native` display coordinates, `gnm_skin_mesh.npz`, `allen_vh_m_cortex_v1.npz`, `colin27_1020_gnm_mapping_v4.json`). No metric BEM solution (`-bem-sol.fif`), source space (`-src.fif`), or head-to-MRI transform (`-trans.fif`) is bundled.

## Goals / Non-Goals

**Goals:** Enforce an auditable offline asset & license verification gate before any inverse solver can exist; document exact bundle-size and license findings.
**Non-Goals:** Running `mne.datasets.fetch_fsaverage` at runtime, shipping 242 MB unbudgeted BEM/source-space files, or exposing unvalidated dipole/sLORETA/dSPM heatmaps.

## Decisions

- Inspect only an explicit local asset directory (`asset_dir`) for `bem_sol`, `source_space`, `head_mri_trans`, and `manifest.json` with SHA-256 digests.
- Return structured `SOURCE_MODEL_ASSETS_UNAVAILABLE` with explicit `"标准模板估计，非个体 MRI 定位"` disclaimer when assets are missing.
- Halt Phase 3 inverse solver work at this gate until a future change approves a compact precomputed forward-model budget (e.g., `ico-4`/`oct-5` BEM + leadfield).

## Integrity is separate from scientific authorization (2026-12-14)

`template-source-gate-v2` reports `assets_verified` independently from `available`.
Missing/invalid/hash-mismatched bundles return specific codes with both fields false.
A hash-matching bundle returns `assets_verified=true`, `available=false`, and
`SOURCE_MODEL_SCIENTIFIC_VALIDATION_REQUIRED`. This includes arbitrary bytes with
matching hashes: this inspector does not parse geometry, verify license rights,
implement an inverse solver or validate localization error. Solver authorization
requires a future reviewed model/coordinate/license/simulation contract.
