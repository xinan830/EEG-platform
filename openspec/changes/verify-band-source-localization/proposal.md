# Proposal

## Why

分频段 sLORETA 已有双汇总和逐帧输出。现有局部验证无法回答同一版程序在全部频段、参考和预处理组合下是否给出可复现的结果，也无法证明 WPF 导出的内容与当前画面一致。

## What Changes

- 为真实 EDF 建立可重复运行的 28 场景验收入口，输出逐场景证据、失败原因与总判定。
- 将独立数值核对、缓存与取消、WPF Release 实机操作、MRI 联动和导出一致性列为交付检查项。
- 保持现有头模、MRI、求解网格、算法、50 Hz 陷波及发布门禁。PSD 联动留作下一项独立变更，本轮只核对共享频段定义。

## Capabilities

### New Capabilities
- `analysis/band-source-verification` 规定分频段源定位验收的输入、可重复性、判定规则及交付证据。

### Modified Capabilities

无。

## Impact

依赖 `build-template-eeg-source-localization` 的现有分析能力。涉及 backend/scripts、backend/tests、桌面端验证与脱敏报告。复用已有 HTTP 接口和本地资产，无新增生产依赖或 WebSocket 消息。原变更的发布与许可任务单独跟踪。
