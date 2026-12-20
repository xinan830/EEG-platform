# G1 全算法一致性审计与联动验收报告（Phase 1）

> 本文为前期实施记录。当前数值、阻断及验收范围以[整改复验](remediation-verification.md)为准。

日期：2026-12-19\
变更：`audit-eeg-analysis-consistency`（Task 1.1–1.12）\
状态：**待独立验收（1.8 实机 WPF 目视走查仍需人工执行，标记 `BLOCKED`）**

## 一、基线与环境（Tasks 1.1, 1.3）

- **Git HEAD**: `c2975ff98f4b416800f02fc3ffe9b791ad93d05a`（审计开始前工作区干净）
- **运行环境**: Windows 11 x64 (`10.0.26300-SP0`), Python `3.12.0`, NumPy `2.5.5`, SciPy `1.18.1`, MNE `1.13.2`, .NET SDK `11.0.101`
- **源定位模板资产**: `manifest_sha256=dd59511e2ce07aeff106da7c7698c85d4f9a87d0f899de62f16a13178e00cca9`, `model_version=v1`, `geometry.vertex_mapping_id=fsaverage-ico5-lh-rh-vertno-v1`
- **匿名真实 EDF 样本**（原始文件 SHA-256 前后均未变化）：
  - `DS1` (`d52b02b23d89`): 1000 Hz, 149.982 s, 28 导原始通道 → **19 导标准皮层**（传统命名 `T3/T4/T5/T6`）
  - `DS2` (`58bf3309e699`): 500 Hz, 300.0 s, 21 导原始通道 → **19 导标准皮层**（现代命名 `T7/T8/P7/P8`）
  - 本地 `storage/brain-platform-v2.sqlite3` `sessions`: 4 行, `0` 个非空 `subject_id`（`paired_subjects = 0`，跨录音继续阻断）
- **固定窗口与容差**：
  - 核心对比窗：`A=[10,30)` vs `B=[35,55)` 秒（`Alpha 8–13 Hz`）
  - Specparam 长窗：`DS2 [10,130)` 秒
  - 联动长窗：`DS1 [10,70)` 秒
  - 确定性同窗/反号容差：`<= 1e-9`（原输出单位）；float32 源定位 `<= 1e-5`

## 二、覆盖清单（Task 1.1）

- **13 个官方 Run 算法**（`BUILTIN_ALGORITHM_FACTORIES`）：`psd`, `rbp`, `stft`（可联动）；`band_ratio`, `brainbeat`, `brainbeat_individualized`, `meditation_feedback`, `fatigue_index`, `cortical_hai`, `faa`, `iapf`, `peak_frequency`, `theta_beta`（固定角色/整段标量分析，不可跨窗联动）。
- **2 个组合检查视图**：`spectral-values`, `custom-frequency-inspection`（只读派生视图，别名到 `psd`）。
- **10 个独立专项面板**：`source_localization`, `specparam`, `connectivity`, `dynamic_connectivity`, `envelope_cap`, `gaussian_hmm`, `entropy`, `microstates`, `pac`（可联动）；`sleep_staging`（+ `sleep_microstructure`，整晚 30s 原始宽带 YASA 分期，专用通道角色门禁，不可跨窗联动）。
- **实时分析**：`/api/live-recordings/sessions/{id}/algorithms/{alg}` 与 `faa-periods`（基于实时样本计数，不参与回溯联动）。

## 三、本轮复现并修复的关键缺陷（Tasks 1.2, 1.4, 1.5, 1.6）

| # | 位置 | 缺陷与复现证据 | 修复方式 | 复验结果 |
|---|---|---|---|---|
| 1 | `specparam_service.py`, `entropy_service.py` | 默认 `whole_recording_before_window_slice` 导致坏段边缘振铃污染清洁段（`DS1 [18,20)s` 实测最大差异 **98.52 µV**） | 显式传入 `OfflinePreprocessingSpec(..., scope="contiguous_clean_segments")`；补 `request.preprocessing is None` 保护 | 已修复，测试通过 |
| 2 | `specparam_service.py` | 单通道坏段扁平化为全局剔除（仅拒收 `Fp1-REF [20,22)s` 时 `O1-REF` 指数偏移 **+0.0272**，时长从 20s 跌至 18s） | 拆分全局 `rej_global` 与逐通道 `rej_ch`，清洁通道独立求解；响应级 `effective_duration_s`/`clean_segment_count` 取保守最小值 | 关闭自动检测时 `O1` 差异降至 **2.08e-08**（20s/20s）；`test_specparam_panel.py` 7/7 通过 |
| 3 | `models/comparison.py`, `comparison_service.py` | `bad_channels.policy="interpolate"` 时 `ComparisonSideSummaryDto` 缺少 `interpolated_channels` 标识 | 新增 `interpolated_channels` 字段并同步写入 `input_evidence` | `has_interpolated_field=True` |
| 4 | `api/comparisons.py`, `comparison_inputs.py`, `comparison_service.py` | 未捕获 `ResearchAnalysisCancelled`/`KeyError`（变 500）；`rbp`/`specparam` 强制 `notch_hz=50.0`；调用 `specparam` 丢弃 `check_cancelled` | 补 404/499 错误映射；保留用户 `side.notch_hz`；透传 `EnvelopeAnalysisExecutionControl` 并为 `specparam`/`entropy` 补 `hasattr(publish_if_active)` 守卫 | `test_eeg_comparisons.py` 通过 |
| 5 | `sleep_microstructure_service.py` | `raw_voltage_channels=True` 绕过导联且导致 `signal_view_sha256` 失配；`policy != "none"` 将 `annotate` 当 `reject` | 移除 `raw_voltage_channels=True` 并使用 `effective_montage`；改为 `policy == "reject"` | `test_sleep_microstructure.py` 通过 |
| 6 | `sleep_staging_service.py` | 缓存命中与并发等待直接返回共享可变对象 | 返回 `model_copy(deep=True)` 并更新 `test_sleep_staging.py` | `test_sleep_staging.py` 通过 |
| 7 | `main.py`, `source_localization_service.py` | `/api/maintenance/cache/clear` 未清理 `source_localization_service` 与正向/逆解算子缓存 | 接入 `clear_caches()` 与 `clear_source_operator_caches()` | 已接线 |
| 8 | `results/topomap.py`, `results/analysis_provenance.py` | `negative_kind` 大小写敏感、`_IDW_GEOMETRY_CACHE` 无锁；`channel is None` 时 `effective_channels` 误取 `channel_mapping.keys()` | 补 `.casefold()` 与 `RLock`；优先读 `channel_mapping["channels"]` / `channel_order` | `test_topomap.py`、`test_analysis_provenance.py` 通过 |
| 9 | 7 个分析服务/响应构建器 | 缓存命中泄漏旧 `effective_evidence["request_id"]`；`dynamic_connectivity`/`envelope_cap`/`gaussian_hmm` 将 `contract.identity` 误填为 `source_sha256`；`entropy` 硬编码 `spectral_1_40` | 全部修正并在 G1 真实 EDF 矩阵逐项断言 `ev_src_sha_ok=True`、`cache_req_id_ok=True`、`band_id='spectral_1_30'` | 全部 `True` |
| 10 | WPF `Analysis.cs`, `ReviewLinkCapabilities.cs`, `Navigation.cs`, `Psd/Connectivity/DynamicConnectivity/EnvelopeCap/GaussianHmm/Microstates/Pac/Entropy/SourceLocalization.cs`, `AnalysisLinking.cs`, `RecordingReviewView.Linking.cs` | **D2** `FocusChannel` 联动 `rbp`/`stft` 触发 `InvalidateSlots` 断链且 `rbp` 漏入摘要；**D3** 7 处缺 `IsProgrammaticSyncActive`；**D4** 6 个面板未重置 `slot.IsStale=false`；**D5/D6** 拖拽取消锁定窗、播放发 HTTP 计算请求；**D10** `StripRefSuffix` 误截双极导联名；**D11** 冻结对比侧误用显示滤波（1–30 Hz）；**D12** 非联动面板未拦、对比窗口可重复弹出 | 全部定点修复（详见 git diff） | WPF Release `Review` 全套 820/820 通过 |
| 11 | `backend/app/scientific/artifact_segments.py` | 零相位 110–140 Hz `annotate_muscle_zscore` 在分段/人工 NaN 切口边缘产生虚假尖峰（实测 `DS1` 未切段 z=0.85，切口处 z=5.02，`O1` 偏移 **0.0678** / 14s） | 增加 `0.25s` 分段边界保护，忽略完全落在滤波器过渡边缘的伪肌电检测 | 开启自动肌电检测 `4.0` + 人工屏蔽 `Fp1` 时，`O1` 差异降至 **4.71e-09**（18s 保守时长）；17/17 伪迹/谱分解测试通过 |
| 12 | WPF 10 个可联动面板 XAML + 7 个 `.xaml.cs` + 4 个 ViewModel + `ReviewLinkCapabilities.cs` | **D1** 10 面板缺 `🔗`/横幅绑定；**D7/D8/D13** 独立面板缺 `CanExport`、`MarkStale`、弹窗后复核与 CSV `input_digest`/`provenance_json`；**D9** `EvaluateTimeWindow` 忽略 `inheritBand` 且 `ComputeTargetDigest` 耦合无关源摘要 | 10 面板补齐 `AnalysisPanelShell` 联动绑定；`Entropy`/`Specparam`/`Microstates`/`Pac` 补 `CanExport`（`Pac` 保留清空式 `SetLoadingStatus` 以兼容既有取消契约）；7 面板补弹窗后快照复核；3 面板补 CSV 溯源头；`ReviewLinkCapabilities` 按 `inheritBand` 校验窗长并去耦合源摘要 | WPF Release `Review` 全套 820 通过（含 1 项 Pac 复跑 90/90）；文件规模、`git diff --check`、OpenSpec 严格校验全通过 |

## 四、已登记的剩余审计项（供评审确认归属后续阶段）

1. **WPF 5 个参数类仍存在 `Channels.FirstOrDefault()` 默认回退（D10）**（`ReviewStftParameters`, `ReviewRbpParameters`, `ReviewScalarParameters`, `ReviewCustomFrequencyInspectionViewModel`, `SleepStagingReviewAnalysisViewModel`）。
2. **后端 `montage_formula_validation.py` 存在 5 套参考公式校验口径**（`channel` / `specifiedpair` 在不同模块不一致）、**5 套时间窗样本取整规则**、**独立专项面板尚未全部提供后端导出端点**。
3. **1.8 真实 WPF 桌面交互走查（`BLOCKED`）**：需人工启动桌面客户端验证完整交互、请求数与截图证据（本报告不伪造桌面点击验收）。

## 五、G1 交接矩阵（`design.md` 模板）

```text
阶段 / 任务号 / 提交号或工作区范围：Phase 1 / Tasks 1.1–1.12 / HEAD c2975ff9 + 本轮未提交修复
变更入口 / 已知影响 / 回退方式：后端 20 个业务文件 + 1 个测试文件（分析/预处理/比较/睡眠/缓存/溯源/肌电边缘保护）+ WPF 36 个文件（联动/D1横幅/D7-D8-D13导出门禁与溯源/D9作用域/播放/IsStale/对比冻结）；回退执行 git checkout -- 对应文件
样本匿名键 / 参考 / 通道 / 窗口 / 预处理 / 算法参数：DS1(d52b02b23d89,1000Hz,19导传统命名)、DS2(58bf3309e699,500Hz,19导现代命名)；REF/AVG × none/reject120；A=[10,30) vs B=[35,55)，联动[10,70)，Specparam[10,130)；Alpha 8-13Hz，notch 50Hz
```

| 场景 | 预期 | 实际 | 独立基准 | 误差及容差 | 结论 | 证据位置 |
|---|---|---|---|---|---|---|
| 核心对比 `DS1/DS2 × REF/AVG × none` | A=A 为 0，B↔A 反号，CSV 摘要一致 | 4/4 `comparable`（PSD 95, RBP 95, 连接 171, 源 12） | 同窗与交换 | `aa_max=0.0`, `swap_err=0.0` (≤1e-9 / 1e-5) | PASS | `scratch/g1_matrix_results.json` |
| 核心对比 `DS1/DS2 × REF/AVG × reject120` | 坏段相交时连接阻断，其余 warning 且反号 | PSD/RBP/源 `warning`、连接 `blocked(0/0)` | 同窗与交换 | `aa_max=0.0`, `swap_err=0.0`, `csv_sha_ok=True` | PASS | `scratch/g1_matrix_results.json` |
| 双侧 AVG 声明于 REF 公式 | `preview` 与 `compute` 均 422 冲突 | `preview=422`, `compute=422`（参考冲突） | 契约规范 | N/A | PASS（拒绝路径通过） | `scratch/phase1_baseline_probe.json` |
| 双侧排除 `O1`（18 导） | PSD/RBP=90，连接=153，模板源预检即阻断 | `a_eff_ch=18`, `90/90/153/0(blocked)` | 组合公式 | 0 误差 | PASS | `scratch/phase1_baseline_probe.json` |
| 双侧插值 `O1` | 保留 19 导并标注 `interpolated_channels` | `a_ch_count=19`, `has_interpolated_field=True` | 契约规范 | N/A | PASS | `scratch/phase1_baseline_probe.json` |
| 重复别名通道 | 422 拒绝 | `status=422` | 契约规范 | N/A | PASS（拒绝路径通过） | `scratch/phase1_baseline_probe.json` |
| `Specparam` 单通道 `Fp1` 坏段（关闭自动检测） | 不污染 `O1` 时长与指数 | 两者均 20.0s，`O1` 差 `2.08e-08` | 清洁基线 | `2.08e-08` | PASS | 本会话复现输出 |
| `Specparam` + 自动肌电检测 `4.0` 遇人工 `Fp1` NaN 切口 | 不应因人工缺口边缘扩散至全通道 | 修复前 `O1` 差 `0.0678` (14s)；修复后 `4.71e-09` (18s) | 清洁基线 | `4.71e-09` | PASS | 本会话复现输出 |
| 跨录音门禁（Task 1.10） | `409 PAIR_VALIDATION_PENDING` | `409 PAIR_VALIDATION_PENDING` | `paired_subjects=0` | N/A | PASS（阻断保持） | `scratch/g1_matrix_results.json` |
| 动态连接 / CAP / HMM / 熵 / 微状态 / PAC / Specparam 120s | 真实数据运行、`source_sha256` 与缓存 `request_id` 正确 | 全部成功，`ev_src_sha_ok=True`, `cache_req_id_ok=True`, `entropy.band_id=spectral_1_30` | 契约规范 | N/A | PASS | `scratch/g1_matrix_results.json` |
| 睡眠分期门禁 | DS1 短录音阻断，DS2(300s) 合格 | DS1 `eligible=False (4 epochs)`, DS2 `eligible=True (10 epochs)` | YASA 30s epoch | N/A | PASS | `scratch/g1_matrix_results.json` |
| WPF 实机连续走查（Task 1.8） | 请求数、旧结果拒收、导出与脱敏截图 | 未在交互式桌面窗口执行 | 人工/UI 自动化 | N/A | BLOCKED | 待人工执行 |

```text
手动操作、命令与环境 / 未执行项及原因：
- 后端 pytest（14 个 suites）: 122 passed, 0 failed（含 3 项修复后重跑）
- 后端伪迹/谱分解/ICA 复验（5 个 suites）: 17 passed, 0 failed
- WPF Release `Review` 测试: 819 passed / 1 skipped（修复 `Pac` 取消契约后重跑 `Pac` 套件 90/90 passed）
- 工程门禁: check_file_sizes.py / git diff --check / openspec validate audit-eeg-analysis-consistency --strict --no-interactive 全部通过 (exit 0)
- 未执行：1.8 真实 WPF 窗口目视走查、4.1/4.2 所列跨模块统一项
需要复核的结论：本轮高/中风险缺陷及肌电边界污染均已根治并通过回归，请确认是否完成 1.8 实机走查或批准进入 Phase 2。
```
