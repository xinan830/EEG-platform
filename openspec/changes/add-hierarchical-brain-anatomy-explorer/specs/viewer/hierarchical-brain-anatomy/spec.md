# Spec Delta

## Purpose

Provide one hierarchical educational directory for all 277 packaged brain structures so users can move from major anatomical groups to individual atlas structures and inspect them in 3D.

## ADDED Requirements

### Requirement: Browse the complete 277-structure directory
The brain viewer SHALL provide one directory containing 104 cortical gyri, 143 deep structures, and 30 cerebellum/brainstem structures. It SHALL show seven named, counted categories: cortical gyri (104), limbic and emotion-memory system (32), thalamus and basal ganglia (84), corpus callosum and ventricles (27), cerebellum (12), midbrain (8), and pons and medulla (10). The directory SHALL allow users to search all structures and expand categories.

#### Scenario: Expand an anatomical group
- **WHEN** the user expands a group in the anatomy browser
- **THEN** the viewer lists the group's available named structures with hemisphere information

#### Scenario: Search structures
- **WHEN** the user enters a structure name or alias
- **THEN** the viewer shows matching structures and their parent groups

#### Scenario: Open the complete directory
- **WHEN** the user opens the anatomy browser
- **THEN** the viewer presents one “Overall brain structures · 277” directory with the seven categories and their structure counts

### Requirement: Control individual structure visibility
The viewer SHALL let users show, hide, or isolate an individual supported structure while preserving group-level visibility controls.

#### Scenario: Isolate one structure
- **WHEN** the user chooses isolate for a structure
- **THEN** the viewer displays that structure and hides other deep and hindbrain structures while keeping the cortical shell available for context

#### Scenario: Restore group visibility
- **WHEN** the user restores the anatomy view
- **THEN** individual visibility overrides are cleared and the default group visibility is restored

### Requirement: Inspect educational structure details
When a user selects a structure in the browser or 3D scene, the viewer SHALL display its available source name, hemisphere, group, and educational description.

#### Scenario: Select a structure
- **WHEN** the user selects an individual structure
- **THEN** the viewer identifies the selected structure and highlights its mesh without presenting it as an individualized clinical finding

#### Scenario: Structure metadata is unavailable
- **WHEN** a mesh label has no metadata entry
- **THEN** the viewer reports that details are unavailable and does not invent a name or function

### Requirement: Explode a selected structure
The viewer SHALL provide a selected-structure explosion control independent from the whole-model explosion control.

#### Scenario: Explode the selected structure
- **WHEN** the user selects a structure and adjusts its individual explosion control
- **THEN** only vertices belonging to that selected atlas structure move outward, while other structures retain their current positions

#### Scenario: Clear individual explosion
- **WHEN** the user resets the anatomy view or selects another structure
- **THEN** the previous structure returns to its base position and the new selection starts with no individual explosion
