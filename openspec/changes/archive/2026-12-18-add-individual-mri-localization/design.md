# Design

## Context
NiiVue keeps the last fractional cursor. A file alone supplies neither anatomical correspondence nor the head transform. Maintain existing template assets, gate and solver. No DB migration.

## Goals / Non-Goals
Local research workstation; point navigation on native scans; no automatic segmentation, no new mesh, atlas warp or clinical claims.

## Decisions
- Auto mode sends only downsampled single-volume grids to loopback Python. Fit MNI152 to scanner RAS with translation, rotation and positive scales; reject low held-out correlation, suspect reflection and insufficient coverage. Cache transforms by input and version. This is approximate display navigation, not individual inference.
- Local viewing is the default on import. Never assume equal origins. Offline Python fits a landmark affine from reviewed pairs with independent check points; link JSON binds SHA-256 and MNI152→scanner RAS mm. No raw MRI upload. Browser only projects display coordinates.
- Independent research mode reads reviewed MNE surface src, three-shell BEM, measured electrodes, trans and original FreeSurfer T1.mgz from a fixed storage directory by digest. Use actual retained source indices and surface RAS→scanner RAS. Reuse the recording's validated preprocessing and quality gates, V float64, original channel ordering, absolute seconds, Hz, SNR 3. Return separate RMS/mean/frame peaks, never paint individual scores on fsaverage.
- New typed POST endpoint + WebView messages, same disconnect/cancellation semantics and 404/409/422 failures. Result tied to recording, request, model and preprocessing digest. No WS changes. No template exports of local imagery.

## Risks / Trade-offs
Affine is approximate. Require external anatomical review, no automatic approval. Personal BEM and digitization are prerequisites. Test geometry, stale updates, binding, failure states, and MNE numerics. Real subject validation separate. Keep new files ≤400 lines by responsibility.

## Migration Plan
Opt-in only. Remove optional inputs and revert viewer/route to roll back; no template or recording writes.
