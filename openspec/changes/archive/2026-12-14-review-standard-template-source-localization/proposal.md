# Proposal

## Why

科研分析路线图阶段 3 要求在编写任何逆问题求解器代码前，先完成标准模板 3D 源定位（fsaverage / BEM / 源空间 / 头-MRI 变换）的资产来源、坐标系、单位、许可证与离线可用性评审。若必备正向模型资产未随应用合法离线打包，必须停在明确不可用门禁，严禁运行时静默下载或展示伪造热区。

## What Changes

- 完成并冻结阶段 3 资产与可行性评审报告（[feasibility-review.md](feasibility-review.md)）。
- 新增纯科学离线资产门禁模块 `backend/app/scientific/primitives/source_localization_gate.py`（`template-source-gate-v2`），仅检查显式配置的本地资产包中的 BEM 解、源空间、head-to-MRI 变换及 SHA-256 清单，永不触发网络下载；在资产缺失时返回 `available=false`、`SOURCE_MODEL_ASSETS_UNAVAILABLE` 及“标准模板估计，非个体 MRI 定位”边界声明。
- 本阶段按硬门槛结论暂不开放逆问题求解器与真实录音 3D 源定位界面，也不阻塞阶段 4 PAC 开发。

## Capabilities

### New Capabilities
- `analysis/template-source-localization-gate`: 标准模板 3D 源定位的离线资产核验、许可边界与不可用门禁。

### Modified Capabilities

## Impact

新增 `openspec/changes/review-standard-template-source-localization/` 与 `backend/app/scientific/primitives/source_localization_gate.py`；不修改任何现有 3D 地形图、RBP、Specparam 或发布打包脚本。
