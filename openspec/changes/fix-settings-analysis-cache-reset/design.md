# Design

## Context
See proposal.md. Every full-result reuse path calls RunRepository.find_completed_cache; dynamic windows already have an exclusive maintenance boundary and busy-work checks.

## Goals / Non-Goals
Make the next identical analysis compute afresh after successful cleanup, while keeping historical results readable by Run id. Preserve reviewed ICA models and raw/configuration ownership.

## Decisions
- Add an idempotent migration for an analysis_run_cache_invalidations ledger keyed by Run id. Maintenance inserts completed Run identities transactionally with dynamic index deletion. All automatic full-result lookups exclude ledger entries, including queue ensure, execution and synchronous calls. Do not rewrite scientific cache keys, timestamps or historical Runs. A new result remains reusable until the next cleanup; durable invalidation survives restart.
- Add clear methods to preparation cache owners. Remove entries and detach in-flight futures using the existing publication-fencing pattern; existing consumers retain ownership until released. Inject the shared owner's bound clear callback at the composition root, keeping analysis.windows independent of preprocessing implementation imports. Tests share that same preparation owner. Do not delete persisted reviewed ICA models.
- Add invalidated_runs to cleanup response and desktop status/count aggregation. Preserve backend-first/local-second ordering and explicit partial-failure errors.
- Preserve explicit request-key idempotency: retrying an old request identity still retrieves that request's history; a new analysis request cannot automatically reuse an invalidated result.

## Risks / Trade-offs
- History files intentionally remain on disk; Settings explicitly reports invalidated results rather than claiming their bytes were freed.
- Active work remains refused by existing request/worker gates. Test that failed/busy cleanup does not invalidate history reuse and that file-removal failure still prevents reuse.
- New ledger adds one row per invalidated Run; source deletion semantics are unchanged.

## Migration Plan
Add migration 27, with repeat-upgrade coverage. Deploy backend and desktop together. Previous binaries ignore the ledger, so rollback restores old automatic reuse behavior but does not lose history. All changed files retain responsibility boundaries and must pass size policy.
