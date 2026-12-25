## Why

真实 WPF 录音 120 格测试有 22 格拒算。各模块把共同单电极参考当成双极，模板求解还重复解析了已验证的输出名。参考不支持与坏段提示难以区分。

## What Changes

- 从完整导联快照验证共同参考，复用物理正端映射及原始列序；不凭显示名放行。
- 保留模板 19 导门槛，区分缺电极、导联不支持与质量拒收。复验真实录音和负例。

## Capabilities

### New Capabilities

- `analysis/review-reference-eligibility`: 历史导联资格和状态反馈。

### Modified Capabilities

- `analysis/eeg-topomap`: 明确完整共同负端的空间规则；数值成功不等于空间结果可用。

## Impact

后端回溯服务、角色识别、桌面联动与提示。无新依赖，无数据迁移，不改科学公式、时间窗、MRI 或头模。
