# 排障与恢复手册

本文档提供跨桌面端与后端的全链路故障定位、回收站管理、缓存失效与 SQLite 升级回滚步骤。

## 1. 使用标识双向追查

- **`X-Action-Id`**：桌面端通过 `DiagnosticActionScope.Begin()` 在同一用户动作的多次 HTTP 请求与重试间传递，后端 `RequestContextMiddleware` 继承并回显至响应头与 `brain_platform.api` 日志。
- **`X-Request-ID`**：每次 HTTP 请求唯一标识，关联桌面 `%LocalAppData%\BrainPlatform\logs\desktop-YYYYMMDD.log` 与后端 `storage/logs/backend-YYYYMMDD.log`。
- **`run_id` / `window_id` / `session_id`**：分别对应持久化运行记录、按需动态窗口与采集/回溯会话。
- **报告/快照反查**：保存的 `execution_snapshot`（`execution-snapshot-v1`）包含脱敏 `recording_key`、`source_sha256`、`input_digest`、实际通道/参考/滤波/ICA 决策与质量检查结果，不依赖当前前端设置。

> 日志默认单文件 `10 MiB` 轮转、最多 `5` 份备份、总保留上限 `30` 个文件；所有路径（Windows / UNC / POSIX home）及 `authorization/token/password/secret` 字段均按 token 边界脱敏，**不会截断尾部 `status=` / `elapsed_ms=` 字段**。

## 2. 常见故障定位顺序

1. 获取错误响应中的 `code`、`request_id`、`message` 与 `details`（`ComparisonDomainError` 等领域错误均为结构化 JSON）。
2. 在桌面日志检索 `request_id=<id>` 或 `action_id=<id>`，确认终态为 `http_completed`、`http_cancelled` 或 `http_failed`。
3. 在后端日志检索同一 `request_id=<id>`，确认进入的路由、预处理/算法耗时与异常阶段。
4. 若为未封卷采集记录，核对目录内是否存在 `recording-summary.json` 以及 `audit.jsonl` 末尾是否有 `completed` / `aborted` 记录。缺失封卷摘要的记录不得当作完整录音发布。

## 3. 项目回收站与缓存清理

- **每项目回收站**：删除的本地 `.wpf` 录音移至 `<project>/ .trash/recordings/`（含 `.trash-meta.json`），后端导入录音置 `sessions.trashed_at`。支持按项目查看、恢复、彻底删除与清空；彻底删除联动触发 `delete_listeners` 清理对应缓存。
- **缓存维护**：`/api/cache-maintenance` 与 `bind_analysis_caches()` 统一清理离线预处理、9 个研究分析服务、波形预览、SpikeNet2 评分缓存、`recording_service` 运行时缓存与 `result_service._completed_run_cache`。纯显示改动不影响科学缓存键。

## 4. SQLite 备份、升级与回滚

1. 升级前停止写入（关闭桌面端与后端进程），使用 SQLite 在线备份接口生成独立的 `*.bak.sqlite3` 并记录 SHA-256。同步保留配置、录音与产物目录，避免遗漏 WAL 中的已提交数据。
2. 按 schema_metadata 中的版本顺序执行事务迁移。032 只为 SpikeNet2 追加源摘要和原始采样率，历史行保留未知。不要手动修改版本号或重复执行单条迁移。
3. 升级后执行 `PRAGMA foreign_key_check` 确认无外键违规，并核对 `analysis_runs` / `sessions` 行数。
4. 回退前停写，另存升级后的数据库、配置和全部新增产物。核验旧备份 SHA-256，恢复到独立目录，使用匹配版本核对 schema_version、integrity_check、索引、请求键、配置摘要和产物引用。核对通过后再切换目录并开放写入，保留新库以便重新升级后核对新增记录，禁止覆盖唯一副本。
