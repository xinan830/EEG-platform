# Spec Delta

## Purpose

Defines reproducible, time-resolved EEG connectivity states from explicitly configured sliding-window network matrices while preserving recording-time coordinates, channel order, quality exclusions, and data-driven state labels.

## ADDED Requirements

### Requirement: Generate windowed connectivity matrices on the recording time axis
The backend SHALL compute one existing connectivity metric and frequency band per request over an explicit absolute recording-time interval. Every matrix SHALL use the same ordered cortical channel set and existing dimensionless `[0,1]` edge-weight semantics; each window SHALL report its absolute start, end, and center in seconds.

#### Scenario: Valid windows preserve absolute timing and channel order
- **WHEN** a request selects a recording interval, metric, band, window length, and step
- **THEN** each returned matrix uses the same ordered cortical channels and reports its exact recording-time coordinates and metric parameters

#### Scenario: A window cannot preserve the common network basis
- **WHEN** a window has insufficient clean epochs, invalid channels, or a channel order that differs from the requested network basis
- **THEN** that window is marked unavailable with a stable reason and is not assigned a state

### Requirement: Exclude invalid windows without bridging recording gaps
The backend SHALL reject a window when its samples overlap a global rejected interval, a rejected interval on any included channel, or non-finite samples; it SHALL preserve absolute window indices and SHALL NOT create a state or transition across an unavailable window.

#### Scenario: Bad windows are omitted without false adjacency
- **WHEN** one or more windows overlap rejected data between two valid windows
- **THEN** the omitted windows retain their unavailable reason and transition statistics do not count a transition across the gap

### Requirement: Cluster valid network windows reproducibly
The backend SHALL cluster upper-triangle edge features with Euclidean KMeans using an explicit state count, random seed, deterministic settings, and per-edge z-score setting. Per-edge z-score SHALL default off. State IDs SHALL remain data-driven and SHALL NOT receive fixed anatomical or physiological meanings.

#### Scenario: A valid state model is produced
- **WHEN** enough valid, variable network windows exist for the requested state count
- **THEN** the response includes a data-driven state label per valid window, per-state mean connectivity matrix, occupancy, occurrence, duration estimate, transition probabilities, candidate-count silhouette diagnostics, and multi-seed ARI stability

#### Scenario: The researcher requests edge-wise standardization
- **WHEN** per-edge z-score is enabled
- **THEN** each edge feature is standardized across valid windows using a recorded mean and scale, constant features are excluded with a reason, and the state-average connectivity matrices remain in their original connectivity scale

#### Scenario: The requested clustering cannot be supported
- **WHEN** too few valid windows or non-constant features remain for the requested state count
- **THEN** the API returns a structured unavailable result with a stable reason and no fabricated state labels

#### Scenario: Small but variable patterns differ in float64 fitting space
- **WHEN** window features pass the declared variance gate and contain distinct float64 rows
- **THEN** the distinct-pattern check uses those actual rows without decimal rounding, and a fitted model with fewer nonempty states than requested is unavailable rather than returning empty state summaries

### Requirement: Isolate cancellation of callers sharing continuous preparation
Concurrent callers SHALL share identical in-flight continuous preparation while retaining independent cancellation. An owner cancellation SHALL NOT cancel a still-valid waiting caller; scientific and read failures SHALL remain failures rather than being silently retried.

#### Scenario: The preparation owner is cancelled while another caller still needs the source
- **WHEN** an owner stops and a waiting caller has not been cancelled
- **THEN** the waiting caller can obtain replacement preparation under the same cache identity without inheriting the cancelled owner's exception

#### Scenario: Shared preparation fails for a scientific reason
- **WHEN** preparation raises a scientific or read error while its owner remains active
- **THEN** waiting callers receive the failure and do not repeatedly recompute the failed preparation

### Requirement: Report model-selection diagnostics without changing requested state count
The backend SHALL report candidate-state-count silhouette diagnostics and repeated-fit adjusted Rand index (ARI) stability. Diagnostics SHALL NOT automatically override the requested state count.

#### Scenario: Candidate diagnostics favor a different state count
- **WHEN** a candidate K has a higher silhouette score than the requested K
- **THEN** the response reports the scores and retains the requested K for the fitted state sequence

#### Scenario: Repeated fits differ in their assignments
- **WHEN** the requested K is fitted with the configured deterministic seed set
- **THEN** the response reports mean and minimum ARI against the primary partition and records the seeds and fit settings

#### Scenario: The requested state count cannot be supported
- **WHEN** the valid window count, feature variance, or state count is insufficient for clustering
- **THEN** the API returns a structured unavailable result with a stable reason and no fabricated state labels

### Requirement: Preserve analysis provenance and compatibility
Every result SHALL record source identity, absolute interval, sampling rate, ordered channels, montage/reference, preprocessing snapshot, metric, band, window length, step, quality policy, clustering settings, random seed, repeat count, algorithm version, and implementation identity. The new capability SHALL NOT change the existing single-window connectivity API or its result contract.

#### Scenario: Reproduce an existing analysis request
- **WHEN** the same recording source and normalized request are analyzed with the same implementation
- **THEN** the cache identity and returned provenance identify the same scientific inputs and settings
