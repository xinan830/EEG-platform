# Spec Delta

## ADDED Requirements

### Requirement: Read long dynamic result indexes in bounded pages
The result service SHALL read completed dynamic results whose total window index exceeds the former single-file size limit. Index metadata and numerical window payloads SHALL be read in bounded ranges, retain integrity verification, and preserve compatibility with existing result artifacts.

#### Scenario: Preview a result with an index larger than the former limit
- **WHEN** a completed dynamic Run has more windows than fit in the legacy 4 MiB index
- **THEN** a bounded preview page returns the requested saved windows and evidence
- **AND** the service does not load all numerical window payloads into memory

#### Scenario: Read windows across a chunk boundary
- **WHEN** a bounded page starts in one storage chunk and ends in the next
- **THEN** the service returns windows in chronological index order with unchanged absolute sample/time bounds, units, quality, and provenance

#### Scenario: Reject a corrupted chunk
- **WHEN** a requested result chunk fails its recorded digest or schema validation
- **THEN** the service returns a structured unavailable/integrity error and serves no partial page as complete

#### Scenario: Read a legacy per-window result
- **WHEN** a completed Run references the current legacy window-index format
- **THEN** existing bounded result readers continue to return its saved values without recomputation or migration of the canonical artifact
