# Design

## Context

The project declares Python `>=3.10,<3.13`, uses Python 3.12.0 as its Windows release interpreter, and resolves a platform-aware `uv.lock`. Current runtime resolution uses NumPy 2.5.4, SciPy 1.18.1, MNE 1.13.2, scikit-learn 1.9.1, AntroPy 0.2.3, mne-icalabel 0.10.0, and specparam 2.0.0rc7. YASA 0.7.0 classifier assets include a LabelEncoder serialized by scikit-learn 0.24.2.

## Goals / Non-Goals

**Goals:** Refresh only dependencies with a verified stable compatible release; maintain platform and Python markers; preserve a reviewable baseline and validation evidence.

**Non-Goals:** Python migration, bulk unconstrained upgrade, algorithm changes, numeric baseline changes without independent review, or claiming clinical validation.

## Decisions

- Keep Python 3.12.0 and `requires-python = ">=3.10,<3.13"` unchanged. The lock may select different versions by Python marker where newer wheels require it.
- Upgrade in dependency groups, beginning with NumPy/scikit-learn and their required resolver changes. Retain the prior SciPy/MNE/AntroPy/mne-icalabel versions if inspection confirms they are already current stable compatible releases.
- Do not silently replace specparam 2.0.0rc7 unless a compatible stable release is verified; record that current feature dependency as an explicit prerelease exception.
- Validate imports, YASA packaged-model inference, scientific numeric reference tests affected by the upgraded group, lock consistency, and frozen packaging prerequisites. Avoid full-suite runs for this dependency-only change.

## Risks / Trade-offs

- [Serialized YASA model may be incompatible with modern scikit-learn] → Run one deterministic packaged-model inference and compare schema/probability validity before accepting the lock.
- [Version markers may accidentally drop Python 3.10/3.11] → Inspect lock resolution markers and run `uv lock --check` against the declared range.
- [Library numerical behavior may shift] → Run only relevant frozen numeric-reference tests; do not rewrite baselines to make failures pass.

## Migration Plan

Resolve and lock each approved group, install the resulting Windows Python 3.12 environment, perform targeted checks, then record versions and caveats. Roll back by restoring `pyproject.toml` and `uv.lock` from the prior revision if runtime or numerical checks fail.
