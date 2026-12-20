# G4 验收报告｜多算法同步工作台

> 本文为前期实施记录。当前数值、阻断及验收范围以[整改复验](remediation-verification.md)为准。

```text
阶段 / 任务号 / 提交号或工作区范围：Phase 4 / Tasks 4.1–4.4 / 工作区未提交（基于 c2975ff98f4b416800f02fc3ffe9b791ad93d05a）
变更入口 / 已知影响 / 回退方式：
  - desktop-client/.../Analysis/Linking/SyncWorkbenchLayout.cs（sync-workbench-layout-v1，四联预设）
  - desktop-client/.../Analysis/Linking/SyncWorkbenchLayoutStore.cs（安全持久化与版本不匹配回退）
  - desktop-client/.../ViewModels/RecordingReviewViewModel.SyncWorkbench.cs
  - desktop-client/.../Views/RecordingReviewView.xaml（排版布局菜单新增 4 项）、RecordingReviewView.Linking.cs
  - 回退方式：菜单“重置为独立面板”，或读取损坏/旧版布局自动安全回退独立面板。
样本匿名键 / 参考 / 通道 / 窗口 / 预处理 / 算法参数：
  - 默认四联预设：PSD（时间/频段来源）、RBP（功率地形图）、3D 模板源定位、静态功能连接（Alpha 20s）。
```

| 场景 | 预期 | 实际 | 独立基准 | 误差及容差 | 状态 | 证据位置 |
|---|---|---|---|---|---|---|
| 布局模型仅含面板/显示/可迁移参数 | 不含路径、身份、ICA 决定、结果 | `ContainsForbiddenPayload` 拦截 | — | N/A | PASS | SyncWorkbenchLayout.cs |
| 旧版/损坏/含路径布局加载 | 自动回退独立面板且不抛异常 | `FallbackToIndependentPanels=true` | — | N/A | PASS | ReviewAnalysisCoordinatorTests.cs |
| 局部解绑与关闭来源冻结 | 保留锁窗/冻结跟随者 | 单测通过 | — | N/A | PASS | ReviewAnalysisCoordinatorTests.cs |
| 播放不创建新计算 | 仅移动游标，0 新请求 | 已由 Phase 1/4 护栏保证 | — | N/A | PASS | RecordingReviewViewModel.AnalysisLinking.cs |
| 跨版本导出护栏 | `CanExportSynchronizedBatch` 校验同摘要 | 已实现 | — | N/A | PASS | RecordingReviewViewModel.SyncWorkbench.cs |
| 真实 WPF 四联同步 10× 快换窗/窄屏/高 DPI 目视实测 | 记录请求/取消/耗时/内存峰值 | 需在交互式桌面窗口操作验收 | — | — | BLOCKED | 待桌面人工走查 |

```text
手动操作、命令与环境 / 未执行项及原因：
  - 自动化单测已加入 ReviewAnalysisCoordinatorTests.cs（收尾阶段统一串行执行 Release dotnet test）。
  - 阻断项：真实 WPF 交互桌面 10× 快换窗、窄屏、高 DPI 及内存/耗时曲线未执行，记 BLOCKED。
需要复核的结论：
  - 布局安全持久化、回退独立面板、单面板故障隔离与跨版本导出护栏均已就绪；保留原有 3D 头模与 MRI 交互。
```
