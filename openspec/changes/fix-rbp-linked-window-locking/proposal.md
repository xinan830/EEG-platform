# Fix RBP linked window locking

## Why

Applying a linked interval to the Review RBP panel currently moves its cursor but leaves the configured 10-second dynamic window unchanged. The displayed range can therefore differ from the interval selected in the link dialog.

## What changes

- Applying a time link to RBP creates an on-demand RBP calculation for the exact absolute interval when its duration is supported by the existing RBP dynamic-window policy, preserving the active channel, montage, preprocessing, reference, and notch configuration.
- The panel displays the actual computed range and a visible locked-range state while the interval is pinned.
- Unlinking time restores the prior dynamic RBP configuration and resumes cursor-following 10-second windows.
- Late responses and cursor movement cannot replace a locked interval result.

## Compatibility and non-goals

No backend algorithm formula, public API, storage schema, topomap geometry, or default RBP window policy changes. Unlinked RBP retains its existing dynamic behavior. This does not add arbitrary static RBP Run persistence.

## Scientific contract

RBP remains backend-computed with its existing units, channel ordering, quality gates, preprocessing snapshot, and absolute-second time contract. The requested interval is rounded to sample boundaries using the existing review cursor mapper; returned actual bounds remain authoritative and are shown as returned.

## Migration and rollback

No data migration is required. Rollback consists of reverting this Review-only change; existing dynamic RBP requests and saved results remain valid.
