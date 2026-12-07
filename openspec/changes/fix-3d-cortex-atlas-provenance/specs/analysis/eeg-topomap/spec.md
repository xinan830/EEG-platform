## ADDED Requirements

### Requirement: 3D cortical atlas labels belong to the displayed template
The desktop atlas view SHALL display the Allen mesh with native Allen gyral labels and Allen-derived lobar labels. Allen's 104-region atlas SHALL be the default atlas selection. This view SHALL NOT expose fsaverage DK or Yeo-7 atlases. The system MUST NOT expose a nearest-point transfer between templates as an anatomical atlas.

#### Scenario: Switch between template atlases
- **WHEN** the operator opens the atlas view or selects an Allen-derived atlas
- **THEN** the visible mesh, colors, legend and hover labels use the selected atlas's template
- **AND** atlas labels, hover details, and region coloring use the same Allen mesh and vertex labels

#### Scenario: Inspect the Allen display fit provenance
- **WHEN** the system serves the Allen cortex asset
- **THEN** the asset identifies its source and display transform
- **AND** any reported convex hull clearance is identified as a convex hull metric
