# Proposal

## Why

Long recordings can finish their numerical analysis but fail when the desktop requests a paged result because the per-window JSON index exceeds a fixed 4 MiB read limit. The current pipeline also performs serialized per-window publication and artifact construction, while scientific computation is globally limited to one active window, leaving multicore systems underused.

## What Changes

- Store dynamic result windows in bounded multi-window chunks with a compact, versioned index while preserving reads of existing per-window artifacts.
- Avoid eagerly duplicating every completed full-run window into the separate on-demand artifact store when the canonical Run artifact already owns the result.
- Record execution, window publication, artifact write, and verification timings separately.
- Add bounded parallel execution only for algorithms whose windows are explicitly independent; preserve chronological execution for stateful replay algorithms and bound native numerical threads.

## Capabilities

### New Capabilities

### Modified Capabilities
- `analysis/result-window-read`: Long dynamic results remain readable through bounded pages when their window count exceeds the former single-index size limit.
- `analysis/persistent-run-queue`: Window-independent batch computation may use bounded concurrency while preserving progress, cancellation, interactive priority, and ordered result publication.

## Impact

Backend Run artifact storage/readers, full-window reuse publication, run execution scheduling, related tests and current OpenSpec requirements. No scientific formulas, sample/time coordinates, channel order, units, quality gates, or algorithm identities change. Existing stored Run artifacts remain readable; new chunk indexes are versioned and atomically published. Raw recordings and historical results are not rewritten.
