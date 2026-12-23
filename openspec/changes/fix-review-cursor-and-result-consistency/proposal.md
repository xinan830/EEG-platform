## Why
回溯面板在预处理变化后可能偏离锁定时间，已失败的结果仍可能用于对比。拖动后恢复播放还会触发非预期的计算。

## What Changes
统一回溯的时间锁、有效结果、跟随调度和同窗去重。保持原有电极顺序、采样时间、单位、API 和科学算法。

## Capabilities
### New Capabilities
- `desktop/review-cursor-consistency`：回溯窗口和结果身份约束。
### Modified Capabilities
无。

## Impact
桌面回溯、按需窗口并行滤波中的只读取消与租约检查、回归测试和使用说明。无数据迁移。
