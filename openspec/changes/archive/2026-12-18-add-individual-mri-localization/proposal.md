# Proposal

## Why
本地影像沿用旧十字线和模板峰值，空切片与错配提示容易误导。用户需要区分浏览、模板配准展示和个体重算。

## What Changes
- 重置本地 MRI 视图，保留标准模板及原有操作。
- 导入 T1 后自动在本机估计模板到个体的映射，保留人工配准入口。
- 基于已重建的个体解剖、实测电极和头到 MRI 配准，按相同 EEG 快照重算，单独显示个体峰值。

## Capabilities
### New Capabilities
- `analysis/individual-mri-localization`: 本地影像查看、配准展示和个体研究求解。
### Modified Capabilities
无。

## Impact
WebView2、WPF 与本地 Python 服务新增可选路径。保留模板、原接口和存储，无迁移。不自动从单张 T1 推断皮层、电极或许可；不承诺临床精度。
