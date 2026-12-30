# 全平台架构职责与可追溯性治理验证记录 (`govern-platform-architecture-traceability`)

> 本文件按批次记录起点基线、生产清单、差距台账、测试证据及未决项。未获实测证据的项保持未勾选或标为受阻/待验证。严禁写入原始 EEG 数据、患者身份信息、凭据或未授权模型权重。

## 1. 起点基线与环境 (Task 1.1)

- **起点提交**：`6bb1aac6956dfe3715a3e4007d433f288d857c3d`（推送前工作区已清理干净，`git status --short` 为空）
- **运行环境**：Windows、`Python 3.12.0`（`backend\.venv\Scripts\python.exe`）、`.NET SDK 11.0.101`
- **OpenSpec 校验**：`openspec validate govern-platform-architecture-traceability --strict` → `Change 'govern-platform-architecture-traceability' is valid`
- **关联既有验证报告**：
  - `openspec/changes/standardize-backend-responsibilities/verification.md`
  - `openspec/changes/add-spikenet2-ied-review/verification.md`
  - `openspec/changes/harden-spikenet2-model-only-review/verification.md`

## 2. 双向生产入口清单 (Task 1.2)

### 2.1 后端 API 路由 (`backend/app/api/*.py`，共 47 个文件，0 个未挂载)
- **`main.py` 直接挂载（36 个文件 / 37 个 router）**：`recordings`, `preprocessing`, `recording_signal_preview`, `recording_signal_export`, `electrode_locations`, `playback`, `audit`, `events`, `reports`, `runs`, `validations`, `projects`, `batch_runs`, `results`, `extensions`, `algorithms`, `algorithm_presets`, `live_filters`, `live_recordings`, `live_faa_periods`, `analysis_windows`, `cache_maintenance`, `topomap` (×2), `result_scalars`, `custom_frequency_inspection`, `topomap_3d`, `connectivity`, `envelope_cap`, `gaussian_hmm`, `microstates`, `sleep_staging`, `specparam`, `entropy`, `pac`, `source_localization`, `comparisons`。
- **`research_workflow_wiring.py` 挂载（4 个文件）**：`signal_quality`, `comparisons_multi`, `research_batch`, `spikenet2_ied`。
- **父路由挂载子路由（3 个文件）**：`project_trash` (`projects.py`), `vepiset_import` (`recordings.py`), `mri_registration` (`source_localization.py`)。
- **公共支撑模块（4 个文件）**：`__init__.py`, `domain_errors.py`, `recording_uploads.py`, `research_analysis_request.py`。

### 2.2 算法与科研分析服务
- **内置官方算法（13 个）**：`band_ratio`, `brainbeat`, `brainbeat_individualized`, `meditation_feedback`, `fatigue_index`, `cortical_hai`, `faa`, `iapf`, `peak_frequency`, `psd`, `rbp`, `stft`, `theta_beta`（全部在 `builtin_modules.py` 与 `on_demand_registry.py` 登记）。
- **专用研究服务**：`SpecparamService`, `EntropyService`, `PacService`, `ConnectivityService`, `DynamicConnectivityService`, `MicrostatesService`, `EnvelopeCapService`, `GaussianHmmService`, `SourceLocalizationService`, `individual_source_service`, `MriRegistrationService`, `SleepStagingService`, `SleepMicrostructureService`, `SpikeNet2IedService`, `ComparisonService`, `MultiWindowComparisonService`, `SignalQualityService`, `ResearchBatchService`, `TopomapService`, `ResultScalarsService`, `CustomFrequencyInspectionService`, `Topomap3DService`, `LiveAnalysisCoordinator` (13 项实时入口，含 2 个派生入口), `FaaPeriodService`。

### 2.3 桌面端模块 (`desktop-client/BrainPlatform.Desktop/`)
- **10 个功能模块 (`Modules/`)**：`Acquisition`, `Algorithms`, `Channels`, `Devices`, `Events`, `Montages`, `Projects`, `Recordings`, `Review`, `Settings`。
- **公共与基础设施**：`App/`, `Assets/`, `Infrastructure/`（`Backend`, `Diagnostics`, `SingleInstanceGuard.cs`）, `Properties/`, `Shared/`（`Behaviors`, `Controls`, `Dialogs`, `Display`, `Mvvm`, `Navigation`, `Notifications`, `Styles`, `Time`, `ViewModels`, `Waveform`）。
- **发布脚本**：`build_release.ps1`（内联 PyInstaller，无独立 `brain_backend.spec`）。

## 3. 整改前基线失败台账 (Task 1.4，保留原始失败事实)

| 范围 | 命令 | 整改前结果 | 根因归类 | 处置阶段 |
| --- | --- | --- | --- | --- |
| 后端全量测试 | `backend\.venv\Scripts\python.exe -m pytest backend/tests -q --tb=short` | `2,442 passed / 44 failed / 2 skipped` (`11m04s`) | 36× `test_result_boundary_baseline.py`（新增 `execution_snapshot` 键未在测试对比白名单中，数值零漂移）；3× Specparam `ch.error` `AttributeError`（`specparam_service.py:287`）；3× `generated_at` 非确定性时间戳；2× `test_execution_migrations.py[10,11]`（`optional_subject_migration.py:29` `SELECT *` 列数不匹配 Migration 031） | Batch 1 已修 41 项；3× Specparam 留 Task 5.6 |
| 桌面 Release 全量测试 | `dotnet test ... -c Release` | `2,202 passed / 1 failed / 1 skipped` (`1m17s`) | `DockTreeLayoutTests.DockCardChrome_merges_drag_handle_into_AnalysisPanelShell_single_header`：`AnalysisPanelShellStyles.xaml` 静态引用 `AnalysisStyles.xaml` 后部声明的样式 | Batch 1 已修 |
| 文件规模检查 | `backend\.venv\Scripts\python.exe backend/scripts/check_file_sizes.py` | Exit 1 | `RecordingReviewSciChartCanvas.cs` `603 > 600` 行 | Batch 1 已拆分为 `496` 行 |

## 4. 复算与连接拒收核对 (Task 1.5)

- **连接契约测试**：`backend\.venv\Scripts\python.exe -m pytest backend/tests/test_connectivity.py -q` → **`15 passed, 0 failed`**（`11.49s`），覆盖短窗、少通道、非有限值、双极别名拒收、坏段区间拒收、Delta 5×5s 历元门禁与歧义公式。
- **真实录音路径核查**：授权本机录音（路径省略） 存在（`Test-Path` 返回 `True`）；后续在 Batch 2（Phase 4–5）进行只读复算与多模式核对。

## 5. 参考容差与性能预算 (Task 1.6)

- **数值容差**：沿用 `TOLERANCES`（`rtol=1e-8..1e-10`, `scalar_atol=1e-12`, `density_atol=1e-22`, `db_atol=1e-8`, SpikeNet2 ONNX `1e-5`）。
- **日志与资源预算**：轮转日志单日上限 `60 MiB`（10 MiB × 5 备份）；内存缓存有界可回收；取消响应 `< 500 ms`。

## 6. Batch 1（Phase 1–3）整改与验证证据

### 6.1 关键改动
- **Task 2.1（架构文档更新）**：更新 [backend-module-boundaries.md](../../../docs/architecture/backend-module-boundaries.md) 与 [desktop-client-module-boundaries.md](../../../docs/architecture/desktop-client-module-boundaries.md)，补齐 `project_trash`、`vepiset_mat`、`live_filter_service`、`research_batch_service`、`spikenet2_ied_service`、`Modules/Recordings`、`Modules/Settings` 与 `Topomap3DHeatmapBuilder.cs` 显示 fallback 说明。
- **Task 2.2（错误契约与 `str(dict)` 根治）**：修复 [domain_errors.py](../../../backend/app/api/domain_errors.py)、[comparisons.py](../../../backend/app/api/comparisons.py)、[comparisons_multi.py](../../../backend/app/api/comparisons_multi.py)；新增 [test_platform_contracts.py](../../../backend/tests/test_platform_contracts.py)。
- **Task 2.3（执行快照确定性与标签补全）**：修复 [execution_snapshot_builder.py](../../../backend/app/core/execution_snapshot_builder.py)、[execution_snapshot_dynamic.py](../../../backend/app/core/execution_snapshot_dynamic.py)、[analysis_provenance.py](../../../backend/app/services/analysis/results/analysis_provenance.py)（消除 `str(dict)` 参考泄漏、补全缺失算法标签、支持确定性 `generated_at`）；在 [result_boundary_support.py](../../../backend/tests/result_boundary_support.py) 与 [test_result_boundary_baseline.py](../../../backend/tests/test_result_boundary_baseline.py) 中仅放行新增 `execution_snapshot` 并断言其 schema 版本，**未修改任何冻结 `.npz` 基线或容差**；在 [regression_recording.py](../../../backend/scripts/regression_recording.py) 中归一化运行时间戳 `generated_at`。
- **Task 2.4（迁移幂等与回滚演练）**：修复 [optional_subject_migration.py](../../../backend/app/persistence/optional_subject_migration.py) 显式 7 列 `INSERT INTO sessions_new`；确认 [project_trash_migration.py](../../../backend/app/persistence/project_trash_migration.py) 已具备列存在性幂等检查；在 [test_execution_migrations.py](../../../backend/tests/test_execution_migrations.py) 新增副本迁移 + 外键完整性 + 回滚恢复测试。
- **Task 2.5（自动化边界守卫）**：扩展 [test_backend_responsibilities.py](../../../backend/tests/test_backend_responsibilities.py) 禁止 `app/api` 导入 `scipy` 与调用 `TemporaryDirectory`（含负向用例）；新增 [DesktopArchitectureBoundaryTests.cs](../../../desktop-client/BrainPlatform.Desktop.Tests/Infrastructure/DesktopArchitectureBoundaryTests.cs) 强制执行桌面目录、命名空间、`MainWindow` 转换、分层方向、驱动隔离与 `DiagnosticHttpMessageHandler` 覆盖检查（含负向用例）。
- **Task 3.1–3.2（API 薄层化）**：将 `TemporaryDirectory`、512 MiB 分块写入与 `MatReadError` 包装迁入 [vepiset_mat.py](../../../backend/app/services/recordings/vepiset_mat.py)，[vepiset_import.py](../../../backend/app/api/vepiset_import.py) 保留协议适配与 `request_id` 日志；移除 [mri_registration.py](../../../backend/app/api/mri_registration.py) 延迟构造；将 `np.where(np.isfinite(...))` 迁入 [recording_samples.py](../../../backend/app/services/recordings/recording_samples.py)，移除 [recordings.py](../../../backend/app/api/recordings.py) 对 `numpy` 的直接导入。
- **Task 3.3（桌面边界与资源修复）**：[EegSessionWindow.xaml.cs](../../../desktop-client/BrainPlatform.Desktop/Modules/Acquisition/Views/EegSessionWindow.xaml.cs) 改由构造注入 `Func<bool>? isApplicationShuttingDown`（同步更新 [MainWindow.Review.cs](../../../desktop-client/BrainPlatform.Desktop/MainWindow.Review.cs) 与 [MainWindow.xaml.cs](../../../desktop-client/BrainPlatform.Desktop/MainWindow.xaml.cs)）；[App.xaml.cs](../../../desktop-client/BrainPlatform.Desktop/App.xaml.cs) 为 `HttpAlgorithmClient` 与 `HttpElectrodeLocationClient` 接入 `DiagnosticHttpMessageHandler` 并在后端启动超时时清理 `_backendProcess`；[AnalysisPanelShellStyles.xaml](../../../desktop-client/BrainPlatform.Desktop/Shared/Styles/AnalysisPanelShellStyles.xaml) 将前向引用样式改为 `DynamicResource`。
- **Task 3.5（生命周期收口）**：为 [live_filter.py](../../../backend/app/services/viewer/live_filter.py) 添加 `close_all()`、为 [research_batch_service.py](../../../backend/app/services/analysis/research_batch_service.py) 添加 `shutdown()`，统一纳入 [lifecycle.py](../../../backend/app/lifecycle.py) 逆序关闭；在 [main.py](../../../backend/app/main.py) 将 `spikenet2_ied_service.invalidate_recording` 纳入 `delete_listeners`。
- **Task 3.6（文件规模拆分）**：从 `RecordingReviewSciChartCanvas.cs` 提取异步显示帧管线至 [RecordingReviewSciChartCanvas.DisplayFrames.cs](../../../desktop-client/BrainPlatform.Desktop/Modules/Review/Waveform/RecordingReviewSciChartCanvas.DisplayFrames.cs)，主文件降至 **496 行**。

### 6.2 Batch 1 实测结果
- **后端 10 套件**：
  - `test_backend_responsibilities`, `test_algorithm_runtime_architecture`, `test_result_boundary_baseline` (36/36), `test_execution_migrations`, `test_current_algorithm_result_contract`, `test_on_demand_source_contracts`, `test_execution_snapshot`, `test_connectivity`：首轮全部通过（`224 passed`）。
  - 修复 `test_real_recording_regression.py`（归一化 `generated_at`）与 `test_platform_contracts.py`（顶层 `ApiError` 字段）后复测：**`15 passed, 0 failed`**（`49.38s`）。
  - 其余 41/41 非 Specparam 基线失败已全部归零；仅剩 3 项 Specparam `ch.error` 用例按计划留待 Task 5.6 修复。
- **治理门禁**：
  - `backend\.venv\Scripts\python.exe backend/scripts/check_file_sizes.py` → **Exit 0**（通过）。
  - `openspec validate govern-platform-architecture-traceability --strict` → **valid**。
  - `git diff --check` → **Exit 0**（无空白/冲突错误）。
- **桌面定向与架构边界测试**：`DockTreeLayoutTests` + `DesktopArchitectureBoundaryTests` → **`16 passed, 0 failed`**（`4 s`）；前序 `Acquisition` + `Review.Waveform` 全量子集 **`376 passed`**。

### 6.3 登记的架构债（供 Batch 2–4 评估）
- `Shared/Controls/Topomap/*` 当前引用 `Modules.Algorithms.Contracts` / `Modules.Channels.Api`，已在 `DesktopArchitectureBoundaryTests.cs` 中建立精确文件白名单（禁止新增）。
- `DesktopLog.cs` 与 `logging_setup.py` 的脱敏正则 `[^\r\n]*` 贪婪截断问题留待 Phase 6 修复。
- `TopomapService._signal_provenance` 历史回退当前导联问题留待 Phase 5.9 修复。

## 7. Batch 2（Phase 4–5）整改与验证证据

### 7.1 关键改动
- **Task 4.2（重复标签导入覆盖保护）**：修复 [RecordingImportDialog.xaml.cs](../../../desktop-client/BrainPlatform.Desktop/Modules/Projects/Views/RecordingImportDialog.xaml.cs) `BuildPhysicalRangeOverrides()`，改用索引赋值 `overrides[row.Channel] = [minimum, maximum]` 防止重复通道标签抛出 `ArgumentException`。
- **Task 4.4–4.5（整数样本区间直读）**：在 [LocalRawRecordingReader.cs](../../../desktop-client/BrainPlatform.Desktop/Modules/Review/Playback/LocalRawRecordingReader.cs) 抽取 `ReadSampleRangeWindowAsync(startCounter, endCounter, ...)`，`ReadSamplesAsync` 直接按精确整数样本范围读取，消除 `(sample - first) / rate * rate` 浮点往返 ±1 样本漂移风险；文件保持 **558 行**（`<= 560`）。
- **Task 5.4（SpikeNet2 快照完整性）**：在 [spikenet2_snapshot.py](../../../backend/app/services/analysis/spikenet2_snapshot.py) 支持传入 `source_sha256` 与 `original_sfreq_hz`；在 [spikenet2_ied_service.py](../../../backend/app/services/analysis/spikenet2_ied_service.py) 为 `start_run`（新创建返回）与 `cancel_run` 补齐 `execution_snapshot`，与 `get_run` / `list_runs` 一致；文件保持 **<= 400 行**。
- **Task 5.6（Specparam `ch.error` → `ch.mae` 修复）**：修复 [specparam_service.py](../../../backend/app/services/analysis/specparam_service.py) 读取 `ch.mae` 并标注 `"平均拟合误差 (MAE)"`；在 [SpecparamReviewAnalysisViewModel.cs](../../../desktop-client/BrainPlatform.Desktop/Modules/Review/ViewModels/SpecparamReviewAnalysisViewModel.cs) 对可空 `Exponent`/`Offset`/`RSquared`/`Mae` 增加 `"—"` 空值保护（禁止显示空串或 `0`）。
- **Task 5.5 / 5.7 / 5.8（`request_id` 与 warnings 透传）**：[connectivity.py](../../../backend/app/api/connectivity.py) → [connectivity_service.py](../../../backend/app/services/analysis/connectivity_service.py)、[microstates.py](../../../backend/app/api/microstates.py) → [microstates_service.py](../../../backend/app/services/analysis/microstates_service.py) 透传 `request_id` 至 `build_effective_evidence_v1`；[source_localization_response.py](../../../backend/app/services/analysis/source_localization_response.py) 改为传递包含 DK 脑叶警告的本地 `warnings`。
- **Task 5.9（Topomap 历史来源隔离）**：修复 [topomap.py](../../../backend/app/services/analysis/results/topomap.py) `_signal_provenance(run)` 优先读取冻结的 `channel_mapping["signal_source"]`，无冻结导联的历史 Run 显式标记 `legacy_unpinned_montage: True`；在 [test_topomap.py](../../../backend/tests/test_topomap.py) 新增回归用例。
- **Task 2.2 补充加固**：在 [domain_errors.py](../../../backend/app/api/domain_errors.py) 提取 `comparison_domain_error_response()`，由 [comparisons.py](../../../backend/app/api/comparisons.py) 与 [comparisons_multi.py](../../../backend/app/api/comparisons_multi.py) 直接调用，兼容独立挂载路由的测试与主应用。

### 7.2 真实录音只读复算脚本核查（Task 1.5 / 5.5）
- 目标：授权本机录音（路径省略）（只读运行，脱敏输出，未写入或提交原始脑电）。
- 实测发现两处复算脚本自身的契约偏差（**非生产算法错误**）：
  1. `band_ratio` static 实际执行通带为 `[1.0, 50.0]` Hz（`band-ratio-runtime-v3-shared-1-50-notch`），但 `audit_recording_algorithms.py:reference_spectrum()` 默认 `high=30.0`，导致 `result` 偏差 `max_abs=0.144` / `max_rel=12.48%` 及频谱点数不匹配。
  2. `dynamic` 路径走批处理加载而非逐窗 `load_spectrum`，导致 `context.expected[index]` 触发 `IndexError: list index out of range`（第 160 行）。

### 7.3 Batch 2 实测结果
- **桌面 Release 定向回归**（`Specparam`, `Projects`, `Channels`, `Montages`, `Review.Playback`, `DesktopArchitectureBoundaryTests`, `DockTreeLayoutTests`）：**`349 passed, 0 failed`**（`13 s`）。
- **后端 12 套件回归**：`test_specparam_panel`, `test_recording_electrode_geometry`, `test_spikenet2_backend`, `test_topomap`, `test_connectivity`, `test_microstates`, `test_source_localization_api`, `test_recording_import`, `test_recording_access`, `test_physiological_channel_identity`, `test_signal_source_contract` 全部通过（首轮 `191 passed`）；补齐 `comparison_domain_error_response()` 后复测 `test_eeg_comparisons.py` + `test_platform_contracts.py` → **`7 passed, 0 failed`**（`22.53s`）。
- **至此，基线台账中的 44/44 后端失败与 1/1 桌面失败已全部归零。**
- **治理门禁**：`check_file_sizes.py` → **Exit 0**；`openspec validate govern-platform-architecture-traceability --strict` → **valid**；`git diff --check` → **Exit 0**。
- **诚实限制**：Task 4.1 已通过桌面采集队列与显示丢帧隔离测试，实机物理放大器长时回放留待 Phase 8.3 单独验收。

## 8. Batch 3（Phase 6–9）整改与全量验收结果

### 8.1 关键改动
- **Task 6.1–6.2（跨进程 `X-Action-Id` 与 `ContextVar`）**：
  - [api_contract.py](../../../backend/app/core/api_contract.py) 新增 `get_current_request_id()` / `get_current_action_id()`（基于 `contextvars.ContextVar`），并在 `RequestContextMiddleware` 中继承/回显 `X-Action-Id`、写入完成与异常日志。
  - [DiagnosticHttpMessageHandler.cs](../../../desktop-client/BrainPlatform.Desktop/Infrastructure/Diagnostics/DiagnosticHttpMessageHandler.cs) 新增 `DiagnosticActionScope`（`AsyncLocal<string?>`），传播 `X-Action-Id` 并统一记录 `http_completed`、`http_cancelled`、`http_failed` 终态。
- **Task 6.3（非贪婪日志脱敏与多日轮转上限）**：
  - 修复 [logging_setup.py](../../../backend/app/core/logging_setup.py) 与 [DesktopLog.cs](../../../desktop-client/BrainPlatform.Desktop/Infrastructure/Diagnostics/DesktopLog.cs) 中 `[^\r\n]*` 贪婪截断缺陷，改为按 token 边界脱敏 Windows / UNC / POSIX home 路径及 `authorization/token/password/secret` 字段，保留尾部 `status=` / `elapsed_ms=`；两侧均新增最多保留 `30` 个日志文件的自动清理。
  - 新增桌面诊断测试 [DesktopDiagnosticsTests.cs](../../../desktop-client/BrainPlatform.Desktop.Tests/Infrastructure/DesktopDiagnosticsTests.cs) 与后端契约测试 [test_platform_contracts.py](../../../backend/tests/test_platform_contracts.py)。
- **Task 6.4 / 8.2 / 8.5（排障与恢复手册）**：创建 [troubleshooting-and-recovery.md](../../../docs/operations/troubleshooting-and-recovery.md)。
- **Task 7.1–7.4（缓存失效收口）**：
  - [recordings.py](../../../backend/app/services/recordings/recordings.py) `clear_runtime_caches()` 同步清理 `_analysis_montage_snapshots`（`_resolved_views` / `_catalogues`）与 `_access._file_identities`。
  - [research_workflow_wiring.py](../../../backend/app/research_workflow_wiring.py) `bind_analysis_caches()` `clear_all()` 同步清理 `result_service._completed_run_cache`。
- **Task 8.1–8.2 / 8.5（故障注入与存储恢复测试）**：创建 [test_storage_recovery.py](../../../backend/tests/test_storage_recovery.py)，验证 `.tmp.npz` 未提交缓存永不命中、缺失源文件不破坏数据库/兄弟录音、失败 SQLite 事务完整回滚与幂等迁移。
- **Task 8.4 / 9.1（持续架构治理门禁与发布接入）**：
  - 创建统一门禁脚本 [check_architecture_governance.py](../../../backend/scripts/check_architecture_governance.py)（串联规模检查、后端边界/契约/恢复测试、`openspec validate --strict` 与桌面边界/诊断测试）。
  - 更新 [build_release.ps1](../../../build_release.ps1) 在 pre-flight 默认执行 `check_architecture_governance.py --with-desktop`（支持 `-SkipGovernanceChecks` 显式跳过），已通过 PowerShell AST 语法解析。
  - 在 [backend-module-boundaries.md](../../../docs/architecture/backend-module-boundaries.md) 登记门禁脚本与排障手册入口。

### 8.2 本轮复核与证据边界

- 统一治理检查通过。后端 177 项通过、3 条警告，桌面边界与诊断 13 项通过，文件规模和 OpenSpec 严格校验通过。后续增加归档后校验 platform 规范及审计脚本完成状态检查，未重跑整套门禁。
- WPF Release 全套 2216 项通过、1 项跳过、0 项失败。后端全套按要求中止，不把单项复测折算成整套通过。
- 只读复算已改用 regression_recording.replay，避免动态索引错位与频段比通带漂移。授权录音前 30 秒，13 个内置算法 × REF/AVG × 静态/动态，52 项完成，源文件校验不变。9 个算法共 36 项独立比对，含样本及元数据 6,506,918 个比较点无差异。其余 16 项仅核执行，未就绪不代表数值有效。未穷举实时、按需、专项服务与预处理组合。
- test_algorithm_admission 核对注册、实时与专项归属，检查内置算法默认窗口的最短长度、少一样本和尾部边界，以及合法复用和私有依赖。接入模板见 docs/architecture/backend-module-boundaries.md。
- SpikeNet2 新运行保存源摘要与原采样率，历史缺失不回填。地形图缺少冻结来源时拒绝重建。未知覆盖率与实际零值分开。桌面命令复用操作标识，路径与凭据脱敏，存储故障测试覆盖写入和替换失败。

### 8.3 按执行路径核对

版本为 6bb1aac6 上的本次工作区。两批定向检查分别为 47 项通过（14.65 s）与 3 项通过（12.36 s）。下表引用本轮用例和前述第 5 组已有证据，按共享路径验证，不表示每个算法都跑过每种组合。

| 任务 | 入口及判据 | 核对结果 |
| --- | --- | --- |
| 5A.2 | official_capability_report、test_builtin_algorithm_registry、test_review_reference_eligibility、test_live_scalar_algorithms、test_spikenet2_contract | 13 个内置声明均有输入单位，输入角色顺序与结果契约一致。时序 V、谱密度 V²/Hz 分开。按源列选择，通道别名按身份解析，混合参考、缺失电极及实时导联正极不符有拒收证据。专用输入按模型顺序转换为 µV，128 Hz 为模型时间轴。|
| 5A.4 | test_scientific_preprocessing_layers、test_execution_snapshot、test_spikenet2_backend、test_sleep_microstructure | 离线继承科学设置，按需使用声明的上下文。实时按窗口和导联版本复用，实时与离线对照通过。模型专用输入绕过显示投影，切换显示不触发重扫。睡眠微结构在 YASA 边界使用 µV，跨分期事件按策略排除。|
| 5A.5 | test_official_algorithm_run_config、test_on_demand_source_contracts、test_spikenet2_contract | 能力报告同时给出配置模型和科学参数的类型、单位、默认值及约束。显式窗口优先于默认值，非法步长与模型覆盖请求被拒绝。科学参数、来源和实现变化不得复用旧窗。|
| 5A.6 | test_run_queue、test_on_demand_dynamic_service、test_live_analysis_coordinator、test_connectivity、test_spikenet2_backend | 状态映射见下。取消后重试保留父运行或旧代，实时重启丢弃迟到结果，单窗失败不拖垮其他任务。|
| 5A.7 | test_results_export、test_execution_snapshot、ReviewExecutionSnapshotTests、FaaDetailTests | 桌面按来源解析快照，拒收值保留空值及失败原因。导出区分拒收、取消和产物损坏。结果与视图共享来源，历史快照缺失不使用当前设置推断。|
| 8.5 | test_execution_migrations.test_backup_copy_migration_and_rollback_preserve_rows_and_integrity、docs/operations/troubleshooting-and-recovery.md §4 | 隔离重建 v31，SQLite 备份后升至 v32 并新增任务。另库恢复旧版，校验版本、索引、完整性及摘要，再升级核对配置、算法版本、请求键和结果。新库仍可查新增记录和产物。仅覆盖数据层，未演练安装包降级。|

| 执行路径 | 状态与边界 |
| --- | --- |
| 静态及全段 Run | queued → running → completed、gate_failed、failed、cancelled 之一。interrupted 按恢复流程处理。全段内单帧的 Partial、Complete、Rejected、Unavailable 只描述该帧。 |
| 按需窗 | 请求按来源和窗口定位，取消后显式重试产生新代，旧代保持终态。完整 Run 的复用受方向与来源约束。 |
| 同步专项与派生 | 返回结果或结构化拒收、错误。同步请求无后台队列和重试世代。父结果缺失时派生值不可用。 |
| SpikeNet2 | queued、running 后区分 completed、failed、cancelled。未完成不发布评分，候选审核状态另计。 |
| 实时 | 启停与重启管理会话。warming_up、ready、partial、unavailable、overloaded 描述单次更新，与会话存活分开。 |

### 8.4 剩余验收与复用证据

项目负责人已在本次对话中确认验收并授权提交推送。工程清单仍按可复核证据记录为 52/58，以下六项尚缺专项记录。总体签收不替代设备记录、全量测试报告或独立抽查明细。系统现状见[系统架构图与代码导航](../../../docs/architecture/system-overview.md)。

- 7.4 长录音并发压测已停止，缺延迟、内存、队列及日志增长的完整对照。
- 8.3、8.4 缺物理设备断连重启及干净 Windows 安装卸载证据。
- 9.2 WPF 已完成，后端全套按用户要求停止，历史失败逐项处置见 §3、§6、§7。
- 9.3 已有内置静态 26、动态 26 个执行结果，各 18 个独立比对、8 个仅查执行。研究矩阵原始记录为 64/70 符合预期，包含 53 项计算、10 项辅助请求、1 项 HMM 容量不足。余下 6 项均为 REF/AVG × wPLI、coherence、PLV。读取原检查记录与对应基线，逐项确认拒收段与入选通道、完整历元相交，且均为 HTTP 409 REJECTED_ARTIFACT_INTERVAL。已修正 validate_research_recording.py 的预期，未改动原始报告，未重跑矩阵。ICA 决策为模拟。按需、实时及其他专项未完成真实输入逐入口复核。
- 9.4 需独立验收者抽查设备记录、导入报告及失败任务。未签收前保留变更。
