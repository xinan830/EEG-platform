# Proposal

## Why
RBP 修改联动窗口后，各面板曾停留在不同游标。分散的时间解析、暂停处理和请求版本管理让同类故障可能再次出现。

## What Changes
- 注册全部回溯面板的执行和锁定能力，统一事件、采样区间、请求生命周期和状态提示。
- 用真实录音和可控延迟回归分别检验输入与调度行为。

- 补齐输入失效后的导出撤销、来源确认、字段所有权、过期绑定隔离、四联恢复和对比长表。

## Capabilities
### New Capabilities
- `desktop/review-panel-dispatch`: 回溯面板调度、锁定、并发和恢复契约。

### Modified Capabilities
无。

## Impact
限 WPF 回溯和测试。保留既有查表规则与跟随偏好。沿用录音绝对秒、通道顺序、滤波、V/float64、HTTP、WebSocket、后台公式、头模和 MRI。无持久化迁移。
- 离线按窗求解统一向前回看，显式跟随成功定位到窗尾；固定区间不移动游标。
