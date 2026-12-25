# Proposal

## Why
回溯 RBP 将 50–90 秒误当成 40 秒动态滑窗，预览通过却被服务端预设列表拒绝。PSD、STFT 有同样问题，联动来源失败使全部目标停止更新。

## What Changes
- 区分普通动态浏览、一次精确区间和持续跟随。联动以文件绝对时间和采样边界为准，保留跟随长度。
- 为谱类按需窗口增加显式单区间计划，前置校验来源与目标；不扩大普通动态滑窗白名单。
- 真实后端请求验证范围、结果和错误；桌面验证来源、目标、解除和跟随。

## Capabilities
### New Capabilities
无。

### Modified Capabilities
- `desktop/review-algorithm-link`: 显式区间联动和预览。
- `desktop/on-demand-dynamic-review`: 按需精确窗口契约与身份校验。

## Impact
WPF 回溯、后端按需请求和队列恢复同步更新；无数据库或 WebSocket 迁移，旧请求默认动态。保留 Welch/STFT 参数、科学版本、通道顺序、单位、导联、预处理、质量门、头模及 MRI。非目标：取消科学或资源限制、扩大算法支持列表、重算历史结果。
