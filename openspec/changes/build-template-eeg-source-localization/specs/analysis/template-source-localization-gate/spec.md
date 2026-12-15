# Spec Delta

## MODIFIED Requirements

### Requirement: Asset integrity never grants solver authorization
The asset inspector SHALL distinguish hash verification from scientific authorization. Solver availability SHALL remain false until an independently reviewed geometry, licensing, forward-model, inverse-solver, and known-source simulation gate is implemented and passes its declared acceptance criteria.

#### Scenario: Files match the local manifest
- **WHEN** all named files match manifest hashes but the scientific acceptance record is missing or failing
- **THEN** asset integrity is reported separately and execution remains unavailable with a scientific-validation-required code

#### Scenario: All scientific gates pass
- **WHEN** the packaged model, license record, coordinate geometry, forward model, inverse solver, and documented known-source robustness evaluation all pass the versioned acceptance criteria
- **THEN** the inspector reports the validated model version and allows only the supported offline template analysis path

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
The desktop SHALL render only source values returned by the authorized analysis result and SHALL bind them to the matching cortical surface identity and coordinate frame. It SHALL display the method, template limitation, selected recording reference, effective average-reference solver projection, time interval, and quality state with the visualization.

#### Scenario: Compatible source result is displayed
- **WHEN** a successful source result matches the loaded surface model and coordinate frame
- **THEN** the desktop maps the returned values to the declared vertices and exposes the result provenance and template notice

#### Scenario: Source result and surface model do not match
- **WHEN** the result model identity, vertex mapping, or coordinate frame differs from the loaded display surface
- **THEN** the desktop refuses to overlay the values and presents an explicit compatibility error
