# 全平台架构职责与可追溯性治理计划

## Why

现有规范已覆盖后端科学职责、Run 来源和请求日志。跨 WPF、设备、本地文件、后端、缓存和交付包仍缺一份能证明职责唯一、结果可复核、异常可定位的整体验收记录。

## What Changes

- 在 Phase 5A 为内置、专项科研和实时算法统一接入要求，覆盖能力登记、输入资格、参数、专用处理、执行状态、结果证据与调用边界。保留各算法的科学规则及现有执行路径。
- 用同一份生产入口清单管理层级、依赖、数据所有权、资源释放和例外，复用现有边界检查。
- 为实时、离线、专用分析和派生结果建立从来源到交付的双向追查规则。
- 验证缓存失效、采集中断、异常退出、升级恢复和脱敏诊断，并让新增模块通过同一套检查。
- 按 [任务书](tasks.md) 分批执行，依照 [设计](design.md) 和 [验收规范](specs/platform/architecture-traceability/spec.md) 留证。

## Capabilities

### New Capabilities

- `platform/architecture-traceability` 规定跨进程职责与证据链的完整性及持续检查。

### Modified Capabilities

无。沿用 observability、analysis/run-provenance、analysis/scientific-backend-boundaries、analysis/offline-scientific-cache 和 desktop/recording-lifecycle 的既有要求。

## Impact

覆盖桌面 Modules、Infrastructure、后端 API、服务、运行时、科学原语、持久化、发布脚本和文档。保留双进程部署与当前科学版本、公式、阈值、模型及头模。范围不含新算法、临床有效性声明或界面重做。

先冻结契约和消费者测试，再按缺口扩充必要的类型化证据。影响 HTTP、WebSocket 或导出时同步更新所有消费者并记录版本与失败行为。数据库变更单独评审和演练回滚。保留原始文件和历史身份，缺失证据明确标为不可复核，禁止双写、推测补值或恢复退役执行器。
