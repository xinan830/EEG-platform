# scientific-runtime-baseline Specification

## Purpose

为 Windows 桌面交付和受支持的 Python 运行环境提供可复建、可验证的科学计算依赖基线，避免库版本变化造成未说明的运行或数值回归。

## Requirements

### Requirement: Scientific runtime dependencies are reproducible across supported Python versions
The backend SHALL lock scientific runtime dependencies to reviewed versions that install on the declared Python range and SHALL record any required prerelease or serialized-model compatibility exception.

#### Scenario: Rebuild supported Windows runtime
- **WHEN** a maintainer synchronizes the backend environment from the committed lock file on a supported Windows Python version
- **THEN** dependency resolution is reproducible and the environment preserves the declared Python 3.10–3.12 support

#### Scenario: Scientific dependency has no compatible stable release
- **WHEN** a required scientific dependency or packaged model cannot operate with a stable compatible release
- **THEN** the exception and its runtime evidence are recorded, and the dependency is not represented as a stable release
