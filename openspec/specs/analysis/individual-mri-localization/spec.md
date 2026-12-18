# Individual MRI localization Specification

## Purpose
Support local T1 navigation of EEG source estimates while separating template display from subject-specific research inference.

## Requirements

### Requirement: Isolate native viewing from template navigation
The viewer SHALL center each imported MRI and suppress template labels, atlas, jumps and template PNG capture on local scans.

#### Scenario: Replace a template at a peripheral peak
- **WHEN** a local volume loads
- **THEN** navigation starts at the volume centre, without the previous peak, and restoration locates the latest valid template target

### Requirement: Automatically map T1 display points
The viewer SHALL request local T1 alignment after import, reuse successful mappings by image and version, and distinguish approximate navigation from subject inference.

#### Scenario: Alignment fails
- **WHEN** orientation, similarity, coverage or bounds checks fail
- **THEN** the viewer shows no projected source point and reports the failure

### Requirement: Map only reviewed manual coordinates
The viewer SHALL bind a reviewed MNI152 to scanner RAS mm registration to the exact MRI and reject mismatched, reflected, ill-conditioned or out-of-bounds mappings.

#### Scenario: Switch scans
- **WHEN** another file is imported
- **THEN** no prior transform or individual peak is applied

### Requirement: Solve with subject anatomy
Individual mode SHALL recompute sLORETA using a reviewed subject source space, three-layer BEM, measured EEG and head-to-MRI transform, with matched recording, reference, channel order and preprocessing, and report dimensionless peaks in scanner RAS mm.

#### Scenario: Missing subject bundle
- **WHEN** no matching reviewed assets exist
- **THEN** the request fails explicitly without substituting a template result

#### Scenario: Select a different window
- **WHEN** an earlier computation returns after inputs change
- **THEN** it cannot overwrite the active peak

### Requirement: Display registration evidence
The viewer SHALL distinguish held-out intensity correlation and in-volume coverage from anatomical accuracy. Display uses scanner RAS mm. Individual computation preserves absolute recording seconds, EEG channel order, preprocessing identity and dimensionless scores.

#### Scenario: Navigate an automatically registered scan
- **WHEN** a valid projection is shown
- **THEN** the viewer shows mapping status, correlation and coverage and clears the metrics on failure or volume replacement
