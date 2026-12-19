# G2 阶段验收报告（Phase 2：前后测对比工作台 · 全场景验收）

验收日期：2026-12-19\
OpenSpec 变更：`unify-eeg-analysis-and-comparison`（阶段一 `1.1–3.3` + 阶段二 `4.1–6.3`）\
对比规则版本：`eeg-comparison-v1`

## 一、环境与边界

- **运行环境**：Windows 11 x64，Python 3.12.0（`backend/.venv`），.NET 10 Release（`BrainPlatform.Desktop`），Node.js
- **未修改范围**：3D 头模几何、皮层网格、MRI 联动面板、50 Hz 陷波策略、ICA 人工审核门禁均未改动
- **本轮全场景测试发现并已修复的问题**：
  - `test_band_source_verification.py::test_api_wpf_dto_parity_psd_bands_and_dimensionless_invariants` 检出阶段一在 Python `SourceLocalizationProvenanceDto` 中新增的 `effective_evidence` 字段在 C# 契约中缺失。已在 [SourceLocalizationContracts.cs](file:///d:/AI/EEG-platform/desktop-client/BrainPlatform.Desktop/Modules/Algorithms/Contracts/SourceLocalizationContracts.cs#L117-L118) 补齐 `[property: JsonPropertyName("effective_evidence")] System.Text.Json.JsonElement? EffectiveEvidence = null`，复验通过（`11 passed`；WPF 定向 `8 passed`）。

## 二、自动化全场景测试结果

| 层次 | 覆盖范围 | 结果 | 耗时 |
| --- | --- | --- | ---: |
| WPF 全量 Release | `BrainPlatform.Desktop.Tests` | **1936 passed, 0 failed, 1 skipped**（共 1937；跳过项为需要外部实机配置的单测） | 52 s |
| Node 3D / MRI | `test_source_display_mapping.mjs`、`test_source_mri_bridge.mjs`、`test_source_native_mri.mjs` | **30 passed, 0 failed** | 0.41 s |
| 后端 3A | `test_eeg_comparisons`、`test_source_localization_*`、`test_source_lobes`、`test_band_source_verification` | **55 passed, 0 failed**（修复 DTO 契约缺失后复验 `11/11`） | 144 s |
| 后端 3B | `test_specparam_*`、`test_connectivity`、`test_dynamic_connectivity_states`、`test_entropy_complexity_map`、`test_pac_*`、`test_microstates`、`test_envelope_cap`、`test_gaussian_hmm` | **104 passed, 0 failed** | 19.04 s |
| 后端 3C | `test_ica_confirmation_gate`、`test_ica_gap_isolation`、`test_physiological_channel_identity`、`test_analysis_provenance`、`test_api_contract`、`test_file_size_policy` | **28 passed, 0 failed** | 10.65 s |
| 工程门禁 | `check_file_sizes.py`、`git diff --check`、`openspec validate unify-eeg-analysis-and-comparison --strict --no-interactive` | **全部通过（exit 0）** | — |

> 注：后端三组 suites 合计 **187 passed, 0 failed**。

## 三、真实授权 EDF 4 格 × 5 指标全场景矩阵（Task 6.1）

- **脱敏样本标识**：SHA-256 前缀 `d52b02b23d89`（`1000.0 Hz`，`28 ch`，`149.982 s`）
- **对比条件**：同一录音两窗 `A = [10.0, 30.0) s`（前测）vs `B = [35.0, 55.0) s`（后测），滤波 `1.0–40.0 Hz` + `50 Hz` 陷波，目标频段 `alpha (8–13 Hz)`；源定位在临时沙箱门禁（`dev_unlocked`）下使用本机既有模型资产运行

| 格号 | 参考 | 坏段策略 | `psd` | `rbp` | `specparam` | `connectivity` | `source_localization` |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `REF` | `none` | `comparable (95/95)` | `comparable (95/95)` | `blocked (0/114)` | `comparable (171/171)` | `comparable (12/12)` |
| 2 | `REF` | `reject` | `comparable (95/95)` | `comparable (95/95)` | `blocked (0/114)` | `comparable (171/171)` | `comparable (12/12)` |
| 3 | `AVG` | `none` | `comparable (95/95)` | `comparable (95/95)` | `blocked (0/114)` | `comparable (171/171)` | `comparable (12/12)` |
| 4 | `AVG` | `reject` | `comparable (95/95)` | `comparable (95/95)` | `blocked (0/114)` | `comparable (171/171)` | `comparable (12/12)` |

- `specparam` 在 4 格中均为 `blocked (0/114)`，原因来自科学质量门禁：`['某侧非周期拟合未通过质量门', '无匹配周期峰']` / `['Specparam 两侧无共同通过质量门的拟合，详见通道质量记录', '没有通过质量门的匹配单元']`（符合“不可比不强行出差值”契约）。

## 四、10 项不变性与负向门禁检查（同一真实 EDF）

| 编号 | 检查项 | 结果 | 实测指标 |
| --- | --- | --- | --- |
| 1 | 同窗一致性（`A = A`） | ✅ PASS | `max_same_delta = 0.0`，返回重叠/一致提示 |
| 2 | 交换反号（`B - A` vs `A - B`） | ✅ PASS | `max_swap_err = 0.0` |
| 3 | 重叠区间提示（`[10, 30)` vs `[20, 40)`） | ✅ PASS | `注意：同一录音中 A 与 B 时间区间存在重叠。` |
| 4 | 通道顺序置换（B 侧倒序，`psd` + `rbp`） | ✅ PASS | `max_perm_diff = 0.0` |
| 5 | 参考导联冲突（`REF` vs `AVG`） | ✅ PASS | `all_blocked = 5/5` |
| 6 | 滤波参数冲突（`1–40 Hz` vs `1–30 Hz`） | ✅ PASS | `all_blocked = 5/5` |
| 7 | 坏段策略冲突（`none` vs `reject`） | ✅ PASS | `all_blocked = 5/5` |
| 8 | 未确认人工 ICA（`ica_infomax`） | ✅ PASS | `all_blocked = 5/5` |
| 9 | 过期快照（`preview_digest` 不匹配） | ✅ PASS | `HTTP 409`（`COMPARISON_PREVIEW_STALE`） |
| 10 | 无损导出与隐私脱敏（CSV + JSON 侧车） | ✅ PASS | `rows = 487`, `comparable = 373`, `max_csv_err = 0.0`, `export_sha12 = 808d0373cf34`，无文件名或盘符路径泄露 |

## 五、跨录音同人对比验收（Task 6.2）

- **状态**：**`blocked`**（任务 `6.2` 保持未勾选 `[ ]`，跨录音模式不计通过）
- **原因**：检查本机目录库 `storage/brain-platform-v2.sqlite3`（`sessions` 表按 `subject_id` 统计多录音配对），结果为 **`paired_subjects = 0`**，缺少已确认同一受试者的多份配对真实录音。
- **已验证单元门禁**：`test_eeg_comparisons.py` 已覆盖受试者冲突 `HTTP 409`（`COMPARISON_SUBJECT_CONFLICT`）、缺受试者标识未确认 `HTTP 409`（`COMPARISON_SUBJECT_CONFIRMATION_REQUIRED`）、显式确认放行及参考冲突阻断。

## 六、后续扩展前置条件登记（Task 5.5，非本轮放行条件）

1. **2c 熵与微状态对比**：熵对比需前置校验双侧通道质量掩码、有效时长与多尺度参数一致性；微状态对比需先经共同模板或匈牙利（Hungarian）匹配后再计算差值。
2. **动态连接状态对比**：当前版本保持并排展示；差值对比需先建立共享聚类中心空间或跨条件模板匹配规则。
3. **批量配对、统计检验与自动报告**：需先补齐纵向 `subject_id` / `session_id` 配对数据表、配对统计与多重比较校正（FDR / 簇置换），以及固定消费 JSON provenance 侧车的报告模板。

## 七、人工验收边界

- 本轮自动化与真实 EDF 后端全链路均已验证；**尚未在真实启动的 WPF 桌面窗口中执行人工点击与 3D 双向色标实机目视走查**。
- OpenSpec 变更 `unify-eeg-analysis-and-comparison` 暂未归档，代码未提交或推送 Git。

## 八、参考与坏道专项复验（2026-12-19）

真实 EDF d52b02b23d89、58bf3309e699 分别在临时库内验证，未跨录音作差。第二份原试运行脚本仅选出 15 个平均参考电极；改用模板电极别名规则后，两份录音的快照均确认包含 19 个平均参考电极。旧 15 导快照不可当作 19 导 AVG 依据。

- REF 和 AVG 分别检查：声明与实际公式冲突，即使两侧同样写错也返回 422；单选 O1 可生成 5 行 PSD。
- 排除原始 O1 后，预检、计算及 JSON 侧车一致为 18 导。PSD、RBP 各 90 行，连接 153 边；模板源定位从预检开始阻断。
- A [10,30) s、B [35,55) s，AVG、Alpha、50 Hz 陷波。两份录音关闭坏段剔除时各返回 12 行源定位结果；开启 120 µV 剔除时各返回 12 行并提示有效时长或窗数不同。
- 后端比较和源定位 API 7 项、WPF Release 定向 5 项通过。桌面摘要预检后显示有效导数，交换后恢复待预检。此次未做完整桌面人工操作或真实 ICA 确认。
