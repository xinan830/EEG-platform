# Spec Delta

## Purpose

让用户将已确认的实际分析时间窗、通道和频段传给兼容面板，同时保留单一播放游标、每个算法自己的执行约束和可追溯的有效参数。

## ADDED Requirements

### Requirement: Explicit scoped links
回溯面板 SHALL 默认独立，支持同一录音的一次传递、按字段跟随与解除。播放、拖动和程序回写不得触发新的科学 Run。

#### Scenario: Fix a completed PSD window
- **WHEN** 用户在 1000 Hz 录音选择已完成的 [10000,30000) 样本和 8–13 Hz 并应用到源定位
- **THEN** 目标预览文件绝对时间 [10,30) 秒、实际参考、有效 19 导及频段，并在确认后显示整窗 RMS 与实际清洁时长

#### Scenario: Unlink frequency
- **WHEN** 目标解除频段跟随后来源更改频段和时间
- **THEN** 仅同步仍关联的时间，保留目标频段，无循环提交

### Requirement: Respect target capabilities
每个目标 SHALL 区分观察通道与计算通道、显示频带与科学通带，并记录来源、列顺序、单位、预处理身份和有效配置；必需条件不足时说明原因。

#### Scenario: Peak without edges
- **WHEN** 来源只选了 10.2 Hz 峰或目标质量门不通过
- **THEN** 提示补充边界或显示质量阻断，不替换成默认频段或默认电极

#### Scenario: Narrow band and independent fits
- **WHEN** 同一选区发送到 Specparam 和 PAC
- **THEN** 不覆盖拟合域和双频网格，独立项可见，未授权 ICA 不执行

### Requirement: Latest accepted inputs only
目标 SHALL 仅接收最新快照的结果；显示切换复用可用数据。

#### Scenario: Late completion
- **WHEN** 用户已更换录音、关闭目标或应用新版参数后旧请求才完成
- **THEN** 不覆盖当前结果、不为旧结果启用导出，切换已加载的 RMS、Mean 和帧不触发重算
