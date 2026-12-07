# Spec Delta

## Purpose

Lets users inspect persistent anatomy details for a selected Allen cortical region alongside the nearest valid scalp-electrode field values from the current review window. The presentation identifies these values as electrode projections and does not represent them as cortical source estimates.

## ADDED Requirements

### Requirement: Keep selected atlas region details visible
When a user pins an Allen atlas region in the 3D review view, the atlas panel SHALL show that region's available name, English name, lobe, and hemisphere metadata until the selection is cleared or another region is selected.

#### Scenario: Pin a cortical region
- **WHEN** the user selects an Allen cortical region
- **THEN** the atlas panel keeps the region's available anatomy details visible after the pointer leaves the region

#### Scenario: Clear the selected region
- **WHEN** the user selects the currently pinned region again
- **THEN** the panel clears the pinned region details

### Requirement: Show current-window nearby electrode field values
For a pinned cortical region, the review view SHALL show up to three spatially nearest electrodes that have valid values in the current topomap field, together with the field's declared unit and actual window range when available. Values SHALL be described as scalp-electrode field projections, not as activity measured or estimated directly in the selected brain region.

#### Scenario: A new review window arrives
- **WHEN** the 3D review view receives a topomap field for a newer analysis window while a region remains pinned
- **THEN** the region selection remains pinned and its displayed electrode values and window range update to that field

#### Scenario: The field has no valid nearby electrode values
- **WHEN** the current topomap field has no valid electrode values
- **THEN** the selected region remains visible and the panel explicitly reports that nearby electrode field data is unavailable

#### Scenario: The selected region has no anatomy entry
- **WHEN** the selected atlas region identifier has no metadata entry
- **THEN** the panel reports the region details as unavailable and does not invent anatomy labels or electrode values
