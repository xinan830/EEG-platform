# Proposal

## Why
Settings deletes dynamic windows but leaves completed full Runs eligible for automatic reuse and retains prepared sources in memory. The 2026-11-30 backend log shows cleanup at 19:52:43 followed by reuse of the same pre-cleanup Run at 19:52:51.

## What Changes
- Invalidate automatic reuse of completed Runs during exclusive maintenance without deleting historical Runs or their scientific artifacts.
- Clear continuous and bounded offline preparation caches owned by the connected backend.
- Report invalidated Run counts in the backend response and Settings completion text.

## Capabilities
### New Capabilities
None.
### Modified Capabilities
- `desktop/cache-maintenance`: reset every automatic full-result reuse path as well as dynamic windows and prepared sources.

## Impact
Backend maintenance, Run repository, additive SQLite migration, offline preparation caches and Settings response consumer/tests. No EEG time, channel order, units, formulas, filters, quality or scientific provenance changes. Historical artifacts and reviewed ICA models remain protected. No new dependencies. Additive response field requires coordinated desktop/backend deployment; migration only adds an invalidation ledger. Rollback preserves historical data. Non-goals: deleting scientific history, OS disk-cache flushing, live acquisition reset, further performance work.
