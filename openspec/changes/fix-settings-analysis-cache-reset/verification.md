# Verification — 2026-11-30

## Root cause and reproduction
The backend log at storage/logs/backend-20261130.log records successful dynamic cleanup at 19:52:43 followed by /api/runs/ensure returning a pre-cleanup completed Run at 19:52:51. The clear action reached the backend, but automatic full-result reuse and offline preparation caches were outside its reset scope. The new full-Run regression initially failed on the absent invalidated_runs field.

## Implemented behavior
- Migration 27 adds a Run-id invalidation ledger without rewriting historical Runs or artifacts.
- Maintenance records completed Runs and deletes dynamic indexes in one transaction after busy checks. The common completed-cache lookup excludes invalidated Runs.
- Shared continuous and bounded preparation caches reset through a composition-root callback. Old preparation work cannot repopulate the cleared continuous cache. Reviewed ICA models remain available.
- Desktop consumes, validates, aggregates and displays invalidated_runs separately from deleted files/bytes. Its existing recording-access exclusion and backend-first ordering remain. Full completion text is available as a tooltip.

## Checks and actual results
- Backend focused suite: **113 passed, 1 skipped**, two dependency deprecation warnings, 28.08 s. Command: backend/.venv/Scripts/python.exe -m pytest -c backend/pyproject.toml backend/tests/test_cache_maintenance.py backend/tests/test_migrations.py backend/tests/test_prepared_source_cache.py backend/tests/test_offline_window_reuse.py backend/tests/test_run_queue.py backend/tests/test_stft_bounded_preprocessing.py backend/tests/test_run_foundation.py backend/tests/test_run_api.py backend/tests/test_preprocessing_architecture_cleanup.py backend/tests/test_offline_execution_cancellation_isolation.py -q. The skipped backend symbolic-link safety test requires privileges unavailable in this Windows environment.
- Backend gate: **60 passed**, 1895 deselected, two existing dependency warnings. Command: backend/.venv/Scripts/python.exe -m pytest -c backend/pyproject.toml backend/tests -m gate -q. An initial dependency-boundary failure was corrected by injecting the preparation reset callback rather than importing preprocessing from analysis.windows.
- Desktop Settings/cache/recording-access regressions: **21 passed** with filter (FullyQualifiedName~CacheMaintenance|FullyQualifiedName~SettingsCacheView|FullyQualifiedName~LocalRawRecordingReaderTests)&FullyQualifiedName!~LinkedDirectoryRefusesBothLocalTreesBeforeDeletingFiles, Release. The omitted existing link test was first executed separately and failed during Directory.CreateSymbolicLink with Windows error 1314 (required privilege unavailable), before reaching product code. It is not counted as passed; the existing safety check remains unchanged.
- File-size policy, git diff --check and openspec validate fix-settings-analysis-cache-reset --strict passed. Migration registration and preprocessing facade remain within existing caps, with responsibility assessments updated.

## Boundaries
All behavioral cleanup tests used temporary recordings/databases/cache roots. User storage was not cleared. No live backend/desktop restart, manual production UI acceptance, full backend/desktop suite or real hardware acceptance was performed. Backend and desktop must both be rebuilt/restarted to activate the new response contract and migration. Historical results remain on disk deliberately; reset prevents automatic reuse rather than deleting scientific history. Explicit retry of an old idempotency request key retains its original request semantics.

Concurrent unrelated working-tree edits to artifact fallback and recording metadata caching were left intact. No commit or push was requested for this fix.
