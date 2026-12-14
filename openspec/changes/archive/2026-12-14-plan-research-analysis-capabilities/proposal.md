# Proposal

## Why

Research-analysis ideas currently mix completed capabilities, unfinished interaction work, and genuinely new scientific methods. A dated, repository-grounded roadmap will prevent duplicate implementation and keep each new method independently reviewable and scientifically auditable.

## What Changes

- Record the verified current state of preprocessing, ICLabel, microstates, sleep microstructure, FOOOF, entropy dependencies, connectivity, and 3D visualization.
- Define a phased roadmap from environment and evidence foundations through entropy, source localization, PAC, dynamic connectivity, envelope states, and HMM.
- Fix the primary Windows x64 execution environment at Python 3.12.0 for this roadmap; do not migrate the interpreter as part of dependency refresh or feature work.
- Require each product capability to be proposed and accepted in its own later OpenSpec change, with its own scientific contract and evidence.

## Capabilities

### New Capabilities

None. This change documents a delivery roadmap and does not add runtime behavior.

### Modified Capabilities

None. Existing product requirements remain authoritative.

## Impact

Documentation only: add `openspec/research-analysis-roadmap.md` and link it from `openspec/roadmap.md`. No code, API, database, dependency, lockfile, recording, or result-format changes are included.

Compatibility impact: Python 3.12.0 remains the fixed primary runtime. The existing `requires-python` range is not silently narrowed or widened. Any dependency candidates must resolve for the fixed Windows x64 environment and preserve the currently declared supported range unless a separate decision changes that contract.

Non-goals: implementing or modifying ICLabel, entropy, source localization, PAC, dynamic connectivity, CAP, HMM, or any other algorithm in this planning change; changing the viewer montage or preprocessing pipeline; claiming clinical validation.

Scientific-contract impact: none in this change. The roadmap requires future work to preserve explicit time coordinates, sample-major `float64` volts, channel order, reference and preprocessing snapshots, quality states, structured failures, and result provenance.

Migration strategy: none. Existing environments, recordings, caches, APIs, and artifacts are untouched.
