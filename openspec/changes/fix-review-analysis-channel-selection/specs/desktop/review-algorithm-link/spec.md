# Spec Delta

## ADDED Requirements

### Requirement: Preserve the selected analysis channel across option refreshes
Review analysis channel selectors SHALL preserve the selected source identity when their available-channel options refresh. If a refreshed result does not contain that source, the panel SHALL present an unavailable result for the selected source; it SHALL NOT substitute another channel.

#### Scenario: Refresh options while the selected source remains available
- **WHEN** a Review analysis panel refreshes its channel options and the selected source remains in the available set
- **THEN** the same source remains selected and subsequent requests continue to identify that source channel

#### Scenario: Refresh results without the selected source
- **WHEN** a Review analysis panel refreshes its result-driven channel options and the selected source is absent from the returned result
- **THEN** the selected source identity remains visible
- **AND** the panel reports that no result is available for that source until the user deliberately chooses another source
