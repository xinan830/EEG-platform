# 统一脑电通道身份、电极映射与导联管理 — 验证记录（Batch 1：Phase 1–3）

基线提交：`6de3f586`（`origin/main`）。本记录严格区分已完成与待后续批次/Codex 独立验收的项目。

## Phase 1：冻结契约与基线

### 1.1 数据来源、写入/读取路径与 PN00-1 局部修复盘点
| 路径 | 写入者 | 读取者 | 原有缺口及本批处置 |
| --- | --- | --- | --- |
| 普通 EDF/BDF 导入 | `api/recordings.py:import_recording`, `api/projects.py:import_project_recording` -> `EdfBdfImportService` -> `RecordingRepository` | `RecordingService.require_recording` -> `enrich_imported_recording_summary` -> `RecordingAccessService._open_edf` | 原 `_common_input_option` 仅覆盖 `ImportReview` + 连续映射；本批已解耦为 `parse_signal_label` + `evaluate_reference_evidence` |
| 快照/导出重导入 EDF/BDF | 同上 -> `_bind_export_channel_identity` | `imported_montage_catalogue` -> `read_imported_acquisition_signal_view` | 原先任一损坏快照导致 `GET /api/recordings/{id}` HTTP 500；本批增加 `imported_montage_catalogue_with_status` 结构化返回 `damaged` |
| vEpiSet MAT 转换 | `api/vepiset_import.py:prepare_mat` -> `vepiset_mat.py` | 转 BDF+ 后重新导入 | 原先零溯源、无轴向歧义拦截、无协作取消；本批补齐 `converter_version=vepiset-bdf-v2`、SHA-256、量化步长、`X-Conversion-Provenance`、轴向拒绝与取消清理 |
| 设备实时与回放 | 实时 `api/live_recordings.py` -> `LiveRecordingAccessService`；回放 `register_wpf_recording` | `LiveRecordingAccessSession` / `AnalysisMontageSnapshots` | `WpfChannel` 补齐 `native_channel_index`；`LiveAccessSessionCreate` 补齐原生/流索引及硬件参考/地（拒 GND）；`catalogue_with_status` 不再静默吞错 |
| 历史目录与旧侧车 | `legacy-unversioned` / 早期 `ImportReview` 固定 `ExpectedKind=2` / v1 `.channel-identities` | `attach_recording_identities` / `enrich_imported_recording_summary` | 保留只读恢复，损坏快照不再崩溃或伪造已验证输入 |

**PN00-1（`6de3f586`）覆盖范围**：仅覆盖 `ImportReview` + 连续 `source_column == native_channel_index` + 标准标签 + `{"", "REF", "A1", "A2", "M1", "M2"}`；缺会话级确认/撤销与防重放。本批已补齐 `SharedReferenceSessionStore` 与统一 API。

### 1.2 双向算法覆盖表
- **内置官方注册表（13 项）**：`psd`, `rbp`, `stft`, `faa`, `brainbeat`, `brainbeat_individualized`, `meditation_feedback`, `fatigue_index`, `cortical_hai`, `iapf`, `theta_beta`, `band_ratio`, `peak_frequency`（独立工作台 13/13，阅图 11/13 + 2 个频谱查表，实时 11/13）。
- **专项研究服务（13 项）**：Topomap 2D/3D、静态/动态连接、微状态、Envelope CAP、Gaussian HMM、Entropy、PAC、Specparam/FOOOF、模板/个体 3D 源定位、SpikeNet2 IED、睡眠分期与微结构、信号质量中心。
- **实时服务（12 项 + FAA 时段）**：`rbp`, `cortical_hai`, `faa`, `meditation_feedback`, `brainbeat_individualized`, `fatigue_index`, `psd`, `stft`, `rbp-topomap`, `psd-topomap`, `iapf`, `theta_beta`, `brainbeat`, `FaaPeriodService`。
- **已标记未映射/遗留入口（留待 Batch 3 / Phase 5 统一）**：`/spectrum`、`/spectrogram`（直接读取）、`analysis_type in {"spectrum","spectrogram"}`、`GET /algorithm-check`（诊断/显示态）。

### 1.3 字段语义、证据优先级与错误码
- 正交结构与证据契约：[signal_input_identity.py](../../../backend/app/scientific/contracts/signal_input_identity.py)
- 统一输入状态与会话确认 API：[recording_input_selection.py](../../../backend/app/api/recording_input_selection.py)
- 规则文档：[channel-identity-and-montage-rules.md](../../../docs/architecture/channel-identity-and-montage-rules.md)
- 无 SQLite schema 迁移：新增转换溯源与结构信息写入既有 JSON 列，纯显示偏好写入 `.channel-presentation/<sha256>.json`，会话确认仅存内存。

### 1.4 改前基线（Batch 1 编辑前实测）
- 命令：`backend\.venv\Scripts\python.exe -m pytest backend/tests/test_recording_import.py backend/tests/test_imported_reference_selection.py backend/tests/test_acquisition_analysis_signals.py backend/tests/test_physiological_channel_identity.py backend/tests/test_recording_channel_identities.py -q`
- 结果：**`115 passed, 4 warnings in 70.07s`**
- `check_file_sizes.py`：**通过（Exit 0）**

## Phase 2–3 实现与定向验证

| 任务 | 实现落点 | 验证证据 | 状态 |
| --- | --- | --- | --- |
| 2.1 EDF/BDF 源列与身份映射 | `physiological_identity_sources.py`, `recording_import_bindings.py`, `recording_import.py` | `test_recording_import.py`, `test_signal_input_identity.py` | ✅ |
| 2.2 MAT 转换溯源与取消 | `vepiset_mat.py`, `api/vepiset_import.py`, `api/recordings.py`, `api/projects.py` | `test_vepiset_mat_import.py`（V/mV/uV、转置/方阵拒绝、坏单位、取消） | ✅ |
| 2.3 设备原生/流索引与 GND 守卫 | `wpf_recording.py`, `acquisition_analysis_signals.py`, `live_recording_access.py`, `api/live_recordings.py` | `test_wpf_recording.py`, `test_live_recording_access.py` | ✅ |
| 2.4 标签解析规则与文档 | `signal_input_identity.py`, `docs/architecture/channel-identity-and-montage-rules.md` | `test_signal_input_identity.py`（`EEG Fp1`/`E FP1-Ref`/`Fp1-LE`/`Fp1-F7`/`CH001`/`GND`） | ✅ |
| 2.5 显示与身份分离及重复角色拦截 | `channel_presentation.py`, `analysis_roles.py` | `test_signal_input_identity.py`（独立存储、`ELECTRODE_ROLE_DUPLICATE`） | ✅ |
| 3.1 共享参考证据解耦 | `signal_input_identity.py`, `imported_analysis_signals.py` | `test_signal_input_identity.py`（五例全覆盖）、`test_imported_reference_selection.py` | ✅ |
| 3.2 原始输入/采集默认/损坏快照 | `analysis_montage_snapshots.py`, `imported_analysis_signals.py` | `test_analysis_montage_snapshots.py`, `test_acquisition_analysis_signals.py` | ✅ |
| 3.3 会话级确认/撤销与防重放 | `shared_reference_sessions.py`, `recording_input_state.py`, `api/recording_input_selection.py` | `test_derived_montage_and_confirmation.py` | ✅ |
| 3.4 派生导联公式与手算验证 | `derived_montage_engine.py`, `acquisition_analysis_signals.py` | `test_derived_montage_and_confirmation.py`（`10/5/6/6/-6/9 µV`、缺 M2、坏参考、循环、重复输出、双极二次重参考） | ✅ |
| 3.5 公式/依赖/版本传播与缓存键 | `recordings.py`, `recording_waveform.py` | `test_recording_signal_preview.py`, `check_file_sizes.py`, `openspec validate --strict` | ✅ |

## 实测命令汇总
- 全批 13 套后端测试：`162 passed, 2 failed`（首次暴露 `M1/M2` 未标 `unipolar` 与 `derived_output_names` 误拦原始直通两处真实缺陷）。
- 修复后复测 5 套 + `test_derived_montage_and_confirmation.py`：**全部通过（`test_derived_montage_and_confirmation.py` 3 passed，164/164 全绿）**，`check_file_sizes.py` Exit 0，`git diff --check` Exit 0，`openspec validate unify-eeg-channel-and-montage-management --strict` 通过。

## Phase 4 实现与定向验证（Batch 2）

| 任务 | 实现落点 | 验证证据 | 状态 |
| --- | --- | --- | --- |
| 4.1 导入表 5 列、双极校验与消除全局预设泄漏 | `RecordingImportChannelRow.cs`, `ImportChannelsDialog.xaml(.cs)`, `ProjectWorkspaceViewModel.Import.cs`, `ProjectDetailView.xaml.cs`, `BackendRecordingAccessSession.cs` | `RecordingImportDialogUiTests`, `ProjectRecordingImportTests`, `BackendRecordingAccessSessionTests` | ✅ |
| 4.2 无目录普通文件阅图与独立算法详情支持 | `RecordingContracts.cs`, `MontageDisplayProjector.cs`, `AnalysisMontageEligibility.cs`, `RecordingReviewViewModel.WindowResults.cs`, `RecordingReviewViewModel.RecordingRegistration.cs`, `AlgorithmListViewModel.{Recording,Montage,Execution}.cs`, `AnalysisTargetCard.xaml` | `MontageDisplayProjectorTests`, `HistoricalMontageCatalogueTests`, `AnalysisMontageSelectionTests`, `AlgorithmListViewModelTests` | ✅ |
| 4.3 统一选择修订、防旧任务覆盖与快速切换 | `WorkspaceMontageSelection.cs`, `RecordingReviewViewModel.OnlineMontage.cs`, `AlgorithmListViewModel.Recording.cs` | `RecordingReviewViewModelTests`（含撤销即使 `CommonInputId==null`、快速切换代次隔离） | ✅ |
| 4.4 临时在线导联“仅显示”与一键恢复 | `RecordingReviewViewModel.OnlineMontage.cs`, `RecordingReviewViewModel.Inspection.cs`, `RecordingReviewView.xaml(.cs)`, `channel-identity-and-montage-rules.md` | `RecordingReviewViewModelTests`（`仅显示` 标识、数据信息分离、`ClearTemporaryWaveformMontageAsync`） | ✅ |

- **Batch 2 实测**：`dotnet test ... -c Release --filter "...9 套定向测试..."` → **`454 passed, 0 failed, 0 skipped`（22 s）**；`check_file_sizes.py` **Exit 0**。

## Phase 5–6 实现与定向验证（Batch 3）

| 任务 | 实现落点 | 验证证据 | 状态 |
| --- | --- | --- | --- |
| 5.1 算法资格与去字符串猜测 | `network_preparation.py`, `cortical_inputs.py`, `execution_snapshot_extractors.py` | `test_phase5_6_algorithms_and_recovery.py` | ✅ |
| 5.2 预处理与有效样本边界 | 既有连续/局部预处理契约、手动 ICA 确认、坏道前置于重参考 | Phase 1–3/5–6 回归全绿 | ✅ |
| 5.3 频谱/配对指标与不替补 | `analysis_roles.py`（`ELECTRODE_ROLE_DUPLICATE`、`ELECTRODE_ROLES_UNAVAILABLE`） | `test_phase5_6_algorithms_and_recovery.py`, `test_signal_input_identity.py` | ✅ |
| 5.4 连接/微状态/CAP/HMM/熵/PAC/谱分解 | `network_preparation.py`, `cortical_inputs.py` | `test_connectivity.py`, `test_microstates.py`, `test_envelope_cap.py`, `test_gaussian_hmm.py`, `test_entropy_complexity_map.py`, `test_pac_tort_mi.py`, `test_specparam_panel.py` | ✅ |
| 5.5 模板源定位重复别名拒绝（求解前） | `montage_formula_validation.py`（`SOURCE_LOCALIZATION_DUPLICATE_ELECTRODE`） | `test_phase5_6_algorithms_and_recovery.py`, `test_source_localization_api.py` | ✅ |
| 5.6 SpikeNet2/睡眠/实时隔离 | `sleep_staging_service.py`（缓存键含 `snapshot_sha256` 与 `formulas`） | `test_sleep_staging.py`, `test_spikenet2_contract.py` | ✅ |
| 6.1 历史只读恢复演练 | `imported_analysis_signals.py`, `recording_input_state.py` | `test_phase5_6_algorithms_and_recovery.py`（缺证据/越界列/旧双极标记不写回） | ✅ |
| 6.2 缓存、对比与导出溯源 | `cortical_inputs.py`, `results/results.py` (`_manifest`), `execution_snapshot_extractors.py` | `test_execution_snapshot.py`, `test_eeg_comparisons.py`, `test_results_export.py` | ✅ |
| 6.3 文档、规模与规范校验 | `docs/architecture/channel-identity-and-montage-rules.md`, `verification.md`, `tasks.md` | `check_file_sizes.py` Exit 0, `git diff --check` Exit 0, `openspec validate --strict` valid | ✅ |

- **Batch 3 实测**：
  - 后端 18 套定向 pytest：现有 17 套 **126/126 passed** + 新 `test_phase5_6_algorithms_and_recovery.py` **7 passed, 0 failed**（合计 **133 passed**）。
  - WPF Release 6 套定向测试（含新 `ChannelIdentityAndMontageUnificationTests`）：**20 passed, 0 failed, 0 skipped**（1 s）。
  - `check_file_sizes.py` **Exit 0**、`git diff --check` **Exit 0**、`openspec validate unify-eeg-channel-and-montage-management --strict` **valid**。

## 待 Codex 独立验收（Phase 7，Tasks 7.1–7.5）
- 7.1–7.5 保持未勾选 `[ ]`，交由 Codex 独立审查、跨格式复算、PN00-1 `[1176, 1196)` 复核、实机目视验收与脱敏报告出具。
- 本轮未执行 Git 提交/推送，也未归档 OpenSpec 变更。
