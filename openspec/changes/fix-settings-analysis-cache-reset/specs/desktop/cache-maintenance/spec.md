## MODIFIED Requirements

### Requirement: Settings exposes rebuildable-cache cleanup
The desktop SHALL provide a single asynchronous clear-cache action in Settings, show progress and completion/failure, prevent repeated submissions, and display deleted-window and newly invalidated full-result counts plus released file bytes after success. It SHALL clear local review display/source cache directories only after backend cleanup succeeds. Active recording access SHALL block local cleanup and new recording access SHALL wait until cleanup finishes. Completion SHALL distinguish invalidated reuse from deleted files and state that historical results remain available.

#### Scenario: Operator clears idle playback caches
- **WHEN** the operator selects clear cache with no open recording access or backend analysis work
- **THEN** the current backend's dynamic cache, prepared sources and the desktop user's two review caches SHALL be cleared and previous full results SHALL lose automatic reuse eligibility
- **AND** the page SHALL report completion and the next review SHALL regenerate derived data

#### Scenario: A recording remains open or a second click occurs
- **WHEN** a recording is open or cleanup is already running
- **THEN** cleanup SHALL be refused or the repeated action disabled without deleting files

### Requirement: Dynamic records and files share a maintenance boundary
POST /api/maintenance/cache/clear SHALL delete the four dynamic-analysis tables' rows and register completed full Runs in a durable reuse-invalidation ledger in one transaction before removing derived dynamic JSON/NPZ files. Cleanup SHALL exclude competing storage/analysis HTTP requests and recovery and reject queued/running analysis work. It SHALL reset artifact read buffers and byte accounting, return deleted row/file counts, newly invalidated Run counts and freed bytes, and use structured errors. No API accepts caller-supplied paths or SQL.

#### Scenario: Stored windows reference missing files
- **WHEN** cleanup finds ready-window records with missing artifacts
- **THEN** it SHALL remove those records and succeed without attempting to decode the missing results
- **AND** a subsequent ensure SHALL create a new window rather than reuse the missing artifact
- **AND** the four cleared tables SHALL be dynamic_analysis_subscriptions, dynamic_analysis_attempts, dynamic_analysis_windows and dynamic_analysis_sessions

#### Scenario: Request or worker is active
- **WHEN** cleanup overlaps another storage/analysis backend request or queued/running analysis work
- **THEN** it SHALL return CACHE_BUSY without deleting records or files or invalidating full-result reuse

#### Scenario: Live acquisition continues during maintenance
- **WHEN** live-filter or live-recording batch requests overlap cache cleanup
- **THEN** those independent requests SHALL remain available
- **AND** maintenance SHALL preserve their transient session state

#### Scenario: Artifact removal fails after records are cleared
- **WHEN** a file cannot be removed
- **THEN** cleanup SHALL report CACHE_FILES_REMAIN with an explicit partial-cleanup message
- **AND** the removed records SHALL remain absent and previous full results SHALL remain ineligible for automatic reuse
- **AND** a later cleanup SHALL be able to remove the remaining orphan files

## ADDED Requirements

### Requirement: Cleanup invalidates automatic full-result reuse
Successful cache cleanup SHALL prevent automatic reuse of all previously completed full analysis results, including after backend restart, while preserving their historical records and artifacts. Newly computed results SHALL remain reusable until the next cleanup. Cleanup SHALL report the number of newly invalidated Runs.

#### Scenario: Same analysis is requested after cleanup
- **WHEN** an identical full analysis is requested after successful cleanup
- **THEN** a new Run SHALL compute rather than reuse a pre-cleanup Run
- **AND** the old result SHALL remain readable by its Run identity
- **AND** a subsequent identical request SHALL reuse the new completed Run

#### Scenario: Busy cleanup or repeated cleanup
- **WHEN** cleanup is refused because work is active
- **THEN** no completed-result reuse eligibility SHALL change
- **WHEN** cleanup is repeated without intervening completed work
- **THEN** it SHALL report zero newly invalidated Runs

### Requirement: Cleanup resets prepared offline sources
Successful cache cleanup SHALL release backend-owned continuous and bounded offline preparation cache entries so the next analysis prepares sources again. Original data, historical scientific artifacts, reviewed ICA models, live acquisition state, time coordinates, channel order, units, quality and provenance SHALL be preserved.

#### Scenario: Prepared sources exist
- **WHEN** idle cleanup succeeds with populated offline preparation caches
- **THEN** a subsequent analysis SHALL prepare its source again
- **AND** previously reviewed ICA model identities SHALL remain available
