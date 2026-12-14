# analysis/template-source-localization-gate Specification

## Purpose

为阶段 3 标准模板 3D 源定位建立离线资产与许可硬门槛：在 BEM 解、源空间、坐标变换与 SHA-256 清单未合法离线打包前，拒绝运行源估计且严禁运行时联网下载或展示伪造热区。

## Requirements

### Requirement: Asset integrity never grants solver authorization
The asset inspector SHALL distinguish hash verification from scientific authorization. Solver availability SHALL remain false until an independently reviewed geometry, licensing and simulation gate is implemented.

#### Scenario: Files match the local manifest
- **WHEN** all named files match manifest hashes
- **THEN** asset integrity is reported separately and execution remains unavailable with a scientific-validation-required code

### Requirement: Offline source localization assets must be verified before solver execution
The system SHALL inspect only an explicit local asset directory for required template BEM solution, source space, head-to-MRI transform, and SHA-256 manifest without performing any network fetch, and SHALL return `available=false` with code `SOURCE_MODEL_ASSETS_UNAVAILABLE` and template-only boundary notice when any asset is missing.

#### Scenario: Required offline BEM and source space assets are absent
- **WHEN** `inspect_offline_source_model_assets` is called without a complete verified local forward-model bundle
- **THEN** it returns `available=false`, `code="SOURCE_MODEL_ASSETS_UNAVAILABLE"`, lists missing assets, and declares `"标准模板估计，非个体 MRI 定位"`
