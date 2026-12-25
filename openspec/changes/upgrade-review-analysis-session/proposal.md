# Proposal

## Why
当前 AnalysisLinkDialogViewModel 必须从已打开的来源面板捕获结果。用户只想换区间，却要重建联动，还可能因来源关闭失去跟随。

## What Changes
- 每份回溯录音拥有一个可编辑分析会话。空工作区可直接选区间、成员和共享条件；面板入口只预填参数。
- 常驻控制栏支持原位换窗、框选、修改成员和独立退出。成员并行接收绝对采样区间，互不等待。
- 迁移工作台和对比入口，删除普通时间联动的来源依赖。

## Capabilities
### New Capabilities
- desktop/review-analysis-session：回溯多算法分析会话、导航与生命周期。
### Modified Capabilities
无。沿用 desktop/review-algorithm-link 的唯一播放游标和离线执行边界。

## Impact
改动限定 WPF Review、布局读取与测试。旧布局只读迁移，新布局保存版本化设置。科学公式、头模、MRI、实时采集、HTTP/WebSocket、通道顺序及 V/µV 契约不变。不建设批量统计或报告。
