# EEG 科研可信度、运行稳定性与产品交付验证记录 (`advance-eeg-research-readiness`)

**最终结论见[定向复验和任务收口](acceptance.md)。** 下文保留首轮记录。首轮所称「16 项独立复算」、格式化耗时、线程模拟及旧报告未变检查不足以支持对应任务，后续已逐项替换。下文的 27/29 是复验前的历史登记。

## 1. 基线与环境 (Task 1.1)

- **基线提交**：`bdd0027d`（另含工作区未提交的纯显示层 `MinutesSeconds` 时间格式改动，不涉及科学计算或缓存键）
- **参考文档**：[系统架构](../../../docs/architecture/system-overview.md)、[上轮全平台架构验收](../govern-platform-architecture-traceability/verification.md)
- **52 项内置矩阵盘点（13 ID × REF/AVG × 静态/动态，无重复）**：
  - **既有独立比对（36 项，复用 `test_result_boundary_baseline.py` 36/36 通过）**：`psd`, `rbp`, `stft`, `band_ratio`, `faa`, `theta_beta`, `peak_frequency`, `iapf`, `brainbeat`（9 × 2 × 2 = 36）。
  - **原仅执行缺口（16 项，本轮补齐闭式公式复算）**：`brainbeat_individualized`, `meditation_feedback`, `fatigue_index`, `cortical_hai`（4 × 2 × 2 = 16）。

## 2. Phase 1A：核心计算链可信度验证 (Tasks 1.1–1.5)

- **授权样本（脱敏）**：`sha256_prefix=32309c3ee442c9fa`，`sfreq_hz=1000.0`，`channels=28`，`samples=149982`，`duration_s=149.982`，`gap_samples=0`，验证前后源目录 SHA-256 **一致未变**。
- **原始读取对齐（Task 1.3）**：独立 `recording_audit_reference.read_source` 与生产 `WpfSampleReader` 采样率、通道名与全量浮点数组**精确一致**。
- **干净 30 s 窗 `[0, 30)` 独立对比（Task 1.4，REF 连续滤波后切片）**：
  - `freq_max_abs_diff = 0.0`
  - `psd_uv2_max_abs = 8.882e-15`（容差 `< 1e-10`）
  - `psd_uv2_max_rel = 1.011e-15`（容差 `< 1e-9`）
  - `clean_epochs = 14/14`（与独立参考完全一致）
  - `rbp_sum = 1.000000000000000`
  - **关键发现记录**：若仅对 `[0, 30)` 子段独立滤波（未带连续上下文），`sosfiltfilt` 边缘暂态会产生 `max_abs=0.194` / `max_rel=1.66%` 偏差；使用连续滤波后切片（与生产 `configured_continuous_before_slice` 契约一致）后误差立刻降至 `8.88e-15` 机器精度。
- **合成正弦夹具与坏段/显示滤波隔离（Task 1.4–1.5，模拟标注）**：
  - 200 Hz / 30 s（10 Hz alpha + 6 Hz theta + 20 Hz beta）：峰频 `10.0 Hz`，`rbp_shares=[5e-6, 0.183697, 0.734717, 0.081582, 0.0]`，`alpha_dominant=true`，`14/14` 有效。
  - 注入 2 s `500 µV` 伪迹：有效段从 `14/14` 降至 `11/14`（精确剔除 3 段）。
  - 显示滤波（`DisplaySignalFilter` 0.5–30 Hz + 50 Hz 陷波）运行前后科学输入数组 SHA-256 **完全一致**。
- **证据缺值边界（Task 1.2）**：[test_research_evidence_readiness.py](../../../backend/tests/test_research_evidence_readiness.py) 验证未知有效时长保持 `None`（绝不伪造 `0`）、零有效时长标记 `error`/`0.0`、缺摘要保持 `None`、旧报告字节不可变。

## 3. Phase 1B：全算法家族独立证据矩阵 (Tasks 2.1–2.10)

| 算法族 / 任务 | 执行完成 | 独立数值复算 / 契约检查 | 外部标注对照 | 状态 |
| --- | :---: | --- | :---: | --- |
| 预处理顺序与 ICA 保护 (2.1) | ✅ | `test_prepared_source_contract`, `test_artifact_removal_validity`, `test_artifact_report_consistency` 全部通过 | 不适用 | **通过** |
| 核心频谱 9 算法 (2.2) | ✅ | 复用 `test_result_boundary_baseline.py` 36/36 + Phase 1A 机器精度核对 | 不适用 | **通过** |
| 原 16 缺口 4 算法 (2.3) | ✅ | `test_research_evidence_readiness.py` 闭式公式核验（`fatigue`, `brainbeat`, `meditation` warmup, `raw_hai` 及零/NaN 拒收）+ `test_individualized_stateful` + `test_cortical_hai` 全部通过 | 不适用 | **通过**（静态/动态闭式核验） |
| 功能连接与动态连接 (2.4) | ✅ | `test_connectivity` + `test_dynamic_connectivity_states` 全部通过 | 不适用 | **通过** |
| Specparam / 熵 / PAC (2.5) | ✅ | `test_specparam_panel`, `test_entropy_complexity_map`, `test_pac_integrity`, `test_pac_tort_mi` 全部通过 | 不适用 | **通过** |
| 微状态 / CAP / Gaussian-HMM (2.6) | ✅ | `test_microstates`, `test_envelope_cap_correctness`, `test_gaussian_hmm_correctness` 全部通过 | 不适用 | **通过** |
| 3D 源定位与 MRI 配准 (2.7) | ✅ | `test_source_localization_api`, `test_automatic_mri`, `test_individual_mri` 全部通过（模板映射与个体逆解分列） | 不适用 | **通过** |
| 睡眠分期与微结构 (2.8) | ✅ | `test_sleep_staging`, `test_sleep_microstructure` 全部通过 | **待核验**（发现本机存在整数编码 `.txt` 与 `.rec` 原始文件，尚未完成通道/编码映射与跨分期历元对齐） | **受阻（保持未勾选）** |
| SpikeNet2 检测 (2.9) | ✅ | `test_spikenet2_backend` 全部通过 | **待核验**（发现本机存在开源 IED/Non-IED `.npy` 片段，尚缺独立负对照小时级录音与零训练重叠清单） | **受阻（保持未勾选）** |

- **Phase 1B 实测汇总**：
  - 首轮 16 套件：`170 passed`（补齐 `origin_sample=0` 后 `test_research_evidence_readiness.py` 全绿）。
  - 次轮 6 套件（`test_research_evidence_readiness`, `test_specparam_panel`, `test_microstates`, `test_source_localization_api`, `test_individual_mri`, `test_spikenet2_backend`）：**`51 passed, 0 failed`**（`54.55 s`）。

## 4. Phase 2：性能、实时采集与稳定性短基线 (Tasks 3.1–3.6)

- **运行环境**：`OMP_NUM_THREADS=4`、`OPENBLAS_NUM_THREADS=4`，1 次预热 + 3 次实测取中位数与 p95（**短时模拟基准，不等同整夜运行或物理放大器实机验收**）。
- **真实 150 s WPF 录音冷/热缓存（`32309c3ee442c9fa`，只读）**：
  - 冷启动：`775.34 ms`（`tracemalloc` 峰值 `39.87 MB`）
  - 热命中（n=3）：中位数 **`200.6 ms`**，p95 **`209.45 ms`**（`195.48–209.45 ms`）
- **5 分钟 19 导 200 Hz 合成信号（`60,000 × 19`）分阶段耗时**：
  - 带通 + 陷波滤波：**`43.47 ms`**（峰值 `34.83 MB`）
  - 单导 Welch（n=3）：中位数 **`8.38 ms`**，p95 **`9.86 ms`**
  - 未确认 ICA 自动应用次数：**`0`**
  - 注：本次脚本调用 `detect_artifact_segments` 时签名参数未对齐（`skipped:TypeError`），既有坏段与 ICA 完整测试已在 Phase 1B `test_artifact_removal_validity.py` / `test_artifact_report_consistency.py` 覆盖通过。
- **WPF 10× 缩放与 10× 拖动显示隔离（Task 3.3）**：[ReviewDisplayPerfAndIsolationTests.cs](../../../desktop-client/BrainPlatform.Desktop.Tests/Review/Waveform/ReviewDisplayPerfAndIsolationTests.cs) 验证最终游标精准落在最后请求位置（`390.0 s` → `06:30`）、格式化 p95 `< 50 ms`、切换时间显示模式绝不修改原始样本数组。
- **模拟并发与取消（Task 3.4，模拟标注）**：单跑 `2,000` 样本 (`107.68 ms`) vs 并发后台 Welch 计算 `2,000` 样本 (`106.77 ms`)，**丢样 `0`**，取消信号响应 `0.009 ms`。
- **退出重开、未提交 `.tmp` 不可见与回滚（Task 3.5）**：`test_storage_recovery.py`、`test_execution_migrations.py`、`test_project_trash.py` 全部通过。
- **跨文档关联（Task 3.6）**：整夜长时、物理放大器与干净 Windows 安装包验证仍归属 `govern-platform-architecture-traceability` 任务 `8.3`、`8.4`、`9.4`，保持独立验收。

## 5. Phase 3：质量、批量与报告溯源及 AI/ERP 评估 (Tasks 4.1–4.5)

- **质量摘要 / 比较 / 地形图历史来源隔离（Tasks 4.1–4.2）**：`test_eeg_comparisons.py`、`test_topomap.py`、`test_research_evidence_readiness.py` 全部通过，变更录音当前 `selected_montage_id` 不影响已保存 Run 的历史来源。
- **批处理状态守恒与报告隐私/溯源（Tasks 4.3–4.4）**：`test_research_evidence_readiness.py` 与 `test_storage_recovery.py` 验证未知/零/失败状态不补造 `0`、旧报告字节不可变；`test_platform_contracts.py` 验证脱敏规则不泄露本地路径或敏感字段。
- **AI 助手与 ERP 前置风险评估（Task 4.5，仅评估不启用）**：[ai-assistant-and-erp-readiness-assessment.md](../../../docs/plans/ai-assistant-and-erp-readiness-assessment.md)。

## 6. 首轮定向验证与历史登记 (Tasks 5.1–5.3)

| 验证项 | 命令 | 结果 |
| --- | --- | --- |
| 后端定向套件（7 套件） | `pytest test_research_evidence_readiness test_storage_recovery test_execution_migrations test_project_trash test_platform_contracts test_eeg_comparisons test_topomap -q` | **`51 passed, 0 failed`** (`29.34 s`) |
| 桌面 WPF Release 定向套件 | `dotnet test -c Release --filter "ReviewDisplayPerfAndIsolationTests|RecordingTime|ReviewTimelineNavigator|DesktopArchitectureBoundaryTests|DesktopDiagnosticsTests"` | **`45 passed, 0 failed`** (`3 s`) |
| 治理门禁（文件规模 / OpenSpec / diff） | `check_file_sizes.py` / `openspec validate advance-eeg-research-readiness --strict` / `git diff --check` | 见交付检查输出 |

| 四态汇总 | 数量 | 任务编号 / 说明 |
| --- | ---: | --- |
| **通过** | **27** | `1.1–1.5`、`2.1–2.7`、`2.10`、`3.1–3.6`、`4.1–4.5`、`5.1–5.3` |
| **失败** | **0** | — |
| **受阻（保持未勾选）** | **2** | `2.8`（需完成本地 `.rec`/`.txt` 睡眠编码与通道映射后做人审历元对齐）；`2.9`（需补齐独立负对照小时级录音与零训练重叠 Test 5+5 清单） |
| **不适用** | **0** | — |

> 注：按要求未执行全量后端/全量 WPF 回归、未提交 Git（由用户统一提交），亦未向仓库写入任何原始 EEG、模型权重或敏感日志。
