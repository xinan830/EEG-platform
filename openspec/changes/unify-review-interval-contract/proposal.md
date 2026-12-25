## Why

同样 60 秒的源定位区间 4–64 s 成功，4.001–64.001 s 却会被拒绝。联动时把完整分段的结果范围当成请求范围还会缩短下游窗口。

## What Changes

- 12 个可联动面板统一显式选区的绝对采样边界，校验时长，区分请求与实际覆盖。
- 保留各算法的完整分段、质量门和有效样本规则；其余 11 个面板保留全段结果查表。

## Capabilities

### New Capabilities

### Modified Capabilities

- `analysis/time-range-contract`: 增加回溯选区求解与覆盖反馈契约。

## Impact

涉及 WPF 回溯和后端按窗请求、科学网格入口。保持秒制 HTTP 字段与全段路径兼容，显式越界需修正后重试；前后端同步升级，无数据库迁移。保持公式、参考、通道顺序、单位、MRI 和 WebSocket 不变。
