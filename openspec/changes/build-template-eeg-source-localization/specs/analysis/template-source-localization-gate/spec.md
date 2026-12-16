# Spec Delta

## MODIFIED Requirements

### Requirement: Asset integrity never grants solver authorization
The asset inspector SHALL distinguish hash verification, scientific authorization, and redistribution approval. Locally staged assets in a source runtime SHALL require the pinned notice and binary hashes, geometry, and approved evidence matching the executing solver. Frozen runtime and packaging SHALL also require explicit redistribution approval.

#### Scenario: Files match the local manifest
- **WHEN** all named files match manifest hashes but the scientific acceptance record is missing or failing
- **THEN** asset integrity is reported separately and execution remains unavailable with a scientific-validation-required code

#### Scenario: All scientific gates pass
- **WHEN** locally staged assets, the pinned notice, coordinate geometry, and approved known-source evidence match the executing solver
- **THEN** the source runtime allows the supported offline template analysis and reports the actual redistribution approval separately

#### Scenario: A new scientific validation is generated
- **WHEN** a simulation completes against the locally staged model
- **THEN** it writes candidate evidence outside the active bundle. Activation requires the exact code-pinned SHA-256 and updates the manifest algorithm version, report digest and size from the approved candidate.

#### Scenario: The running solver differs from its approved evidence
- **WHEN** the executing algorithm version, approved algorithm version, and manifest version differ
- **THEN** the inspector returns the scientific-validation-required code with the version mismatch and does not read recording data

#### Scenario: Redistribution approval is pending
- **WHEN** the Windows release packaging check or frozen runtime encounters a model without recorded redistribution approval
- **THEN** packaging and frozen solver execution remain blocked even if local scientific validation has passed

## ADDED Requirements

### Requirement: Template source estimation requires a complete offline forward model
The system SHALL execute template source estimation only with a locally packaged and hash-verified sensor geometry, head model/BEM solution, cortical source space, coordinate transform, and model manifest. Runtime network access SHALL NOT be used to obtain or repair these assets.

#### Scenario: A required model asset is missing or invalid
- **WHEN** a required asset is absent, malformed, has an unexpected coordinate frame, or fails its declared digest
- **THEN** analysis returns a stable structured unavailable error and does not produce or display source activity

#### Scenario: Model assets are complete and verified
- **WHEN** every required local model asset and its metadata pass validation
- **THEN** the analysis may proceed to input validation and solver authorization without downloading data

### Requirement: Source estimation uses the selected recording signal contract
The system SHALL bind each estimate to the recording's absolute time range, ordered analysis channels, sampling rate, physical units, selected montage, and explicit preprocessing and artifact-quality snapshot. The EEG inverse solution SHALL use an explicitly declared average-reference projection applied consistently to measured data and the forward model. The response SHALL distinguish the selected recording montage/reference from the effective source-estimation reference.

#### Scenario: Recording channels map to supported template sensors
- **WHEN** the selected interval has sufficient supported EEG sensors with valid coordinates and the average-reference projection can be formed
- **THEN** the solver uses exactly the declared channel order and matching sensor geometry, applies the same average-reference projection to data and forward model, and records both the selected recording reference and effective solver reference

#### Scenario: Sensor geometry or reference cannot be resolved
- **WHEN** a selected channel has no valid sensor position, the geometry is insufficient, or the average-reference projection cannot be constructed consistently for data and forward model
- **THEN** analysis returns a structured unavailable reason and does not silently substitute another channel set or solver reference

#### Scenario: Rejected or non-finite samples are present
- **WHEN** preprocessing marks samples invalid or the selected data contain non-finite values
- **THEN** the solver excludes those samples according to its declared segmentation policy and preserves their absolute-time gaps in the result, or returns unavailable when no adequate clean interval remains

#### Scenario: A reviewed ICA model is reused with an equivalent fit input
- **WHEN** source localization requests an explicitly reviewed ICA model and its effective fit band, ordered signal/reference view, notch, rejection policy, and valid-sample mask match the reviewed input
- **THEN** a downstream analysis-band difference alone does not invalidate the reviewed model
- **AND** changes to an effective fit input or to a dedicated EOG/ECG scoring band used to create the review decision require a new review

#### Scenario: ICA fitting has rejected samples
- **WHEN** a recording has rejected or non-finite samples
- **THEN** the ICA broadband fit and dedicated scoring references are masked before filtering and filtered independently across contiguous runs
- **AND** the review and application use the same valid-sample mask and fingerprint

#### Scenario: Source summary is requested with different display frame counts
- **WHEN** the same analysis window and preprocessing are requested with different display frame counts
- **THEN** the summary uses all eligible resampled clean samples and remains unchanged

#### Scenario: A request ends between samples or resolves repeated resampling positions
- **WHEN** the window is a half-open recording interval and multiple requested times resolve to the same output sample
- **THEN** every original sample inside the interval is eligible and each clean-run output sample contributes at most once

#### Scenario: Analysis inputs are invalidated during execution
- **WHEN** a recording is invalidated or the analysis cache is cleared before its result is published
- **THEN** the service returns SOURCE_LOCALIZATION_INPUT_INVALIDATED without caching the obsolete result
- **AND** invalidating another recording does not discard this request

### Requirement: Source estimates expose method, units, uncertainty, and template limits
Every successful response SHALL identify the inverse method, model and algorithm versions, estimated quantity and unit, time basis, effective channels, selected recording reference and average-reference solver projection, preprocessing snapshot, quality coverage, and template-model limitation. Estimates SHALL be described as standard-template estimates and SHALL NOT imply individual MRI localization or clinical diagnosis.

#### Scenario: Estimate is returned for a recording
- **WHEN** a source estimate completes successfully
- **THEN** the response includes reproducible provenance, explicit value units and time coordinates, quality/coverage information, and the notice "标准模板估计，非个体 MRI 定位"

#### Scenario: Estimate has insufficient valid data
- **WHEN** the clean interval, channel coverage, covariance, or solver quality does not meet declared thresholds
- **THEN** the response reports a structured unavailable status and reason, with no zero-filled or stale source values

### Requirement: Desktop visualization preserves source-model identity

The response SHALL identify the display contract for full-window summary, frame payload and cortical geometry. The desktop SHALL verify this identifier, the surface identity, coordinates, vertex order, units and requested montage before applying results. The only approved solver version SHALL be `source-localization-v2-full-window-summary`, and it SHALL remain in provenance and exports.

#### Scenario: An approved solver revision retains the same display contract
- **WHEN** the backend returns a scientifically approved version with the same display contract
- **THEN** the desktop renders compatible summary and frame values and retains the exact solver version in exports

#### Scenario: Two requests apply a shared MNE inverse
- **WHEN** concurrent production requests reuse an inverse operator that MNE temporarily mutates while preparing its copy
- **THEN** applications of that operator are serialized, waiting requests remain cancellable, and both requests retain their own channel data and results

#### Scenario: A request solves several full-window batches
- **WHEN** the model passes strict verification and the local asset signature remains stable within the request
- **THEN** its batches reuse that approval and the service performs a strict verification before returning or storing the result in the analysis cache

### Requirement: Exported source results retain resolvable identities

Provenance and image/table exports SHALL include the source recording SHA-256 when available and the backend implementation version. They SHALL identify the ico-5 solver surface separately from the actual ico-6 display mesh and mapping asset. The desktop SHALL accept only the current approved solver version.

#### Scenario: Source result is exported with the ico-6 display mesh
- **WHEN** the desktop exports a successfully displayed ico-5 source estimate on the declared ico-6 mesh
- **THEN** provenance and exports include the ico-5 solver identity, ico-6 mesh ID/version, mapping ID and containing asset SHA-256, plus the source hash and backend implementation version when available

#### Scenario: Result uses an unapproved algorithm or display mapping
- **WHEN** the algorithm version or ico-6 display mesh/mapping identity differs from the current approved contract
- **THEN** the desktop refuses to render or export the result

The desktop SHALL render authorized estimates only on matching cortical geometry. A higher-resolution display mesh MAY be used with a validated mapping while preserving ico-5 solver provenance. The view SHALL show method, template limitation, references, time interval, and quality state.

#### Scenario: Compatible source result is displayed
- **WHEN** a successful source result matches the loaded surface model and coordinate frame
- **THEN** the desktop maps the returned values to the declared vertices and exposes the result provenance and template notice

#### Scenario: Source result and surface model do not match
- **WHEN** the result model identity, vertex mapping, or coordinate frame differs from the loaded display surface
- **THEN** the desktop refuses to overlay the values and presents an explicit compatibility error

#### Scenario: Higher-resolution display surface is loaded
- **WHEN** an ico-5 source estimate is rendered on an ico-6 pial display mesh
- **THEN** the desktop applies only the declared and validated ico-5-to-ico-6 display mapping, preserves source-result provenance as ico-5, and labels the higher-resolution mesh as display geometry rather than higher-resolution source estimation

#### Scenario: High-resolution display mapping is absent or invalid
- **WHEN** the display mapping is missing, has an invalid digest, or fails vertex/topology validation
- **THEN** the desktop rejects the overlay and reports the compatibility failure rather than silently using nearest-vertex or stale values

#### Scenario: Template MRI is opened at a source point
- **WHEN** source navigation opens the bundled MNI152 template in the multiplanar layout
- **THEN** the three orthogonal views and the native 3D volume show the linked MNI305-to-MNI152 target without a pial mesh overlay
- **AND** moving the cursor shows RAS coordinates in millimeters without the raw voxel and intensity string
- **AND** an unregistered local MRI disables source navigation until the template is restored at the latest valid target

#### Scenario: MRI navigation is closed while asynchronous work is pending
- **WHEN** the user returns to the source view while MRI initialization, source navigation, or template restoration is pending
- **THEN** the completed operation SHALL NOT reopen the MRI view or overwrite the newer view state
