# SpikeNet2 纯模型检测与候选复核 — 验证报告（Phases 1–5）

日期：2026-12-29
变更：`harden-spikenet2-model-only-review`
范围：Phase 1–5（第 6 阶段 6.1–6.2 留待独立验收者复核，本文档不代签临床准确率或独立验收结论）

---

## 1. 冻结契约、资产与兼容基线（Phase 1）

### 1.1 版本与模型身份
| 项 | 值 |
| --- | --- |
| 默认输入契约 | `spikenet2-ied-input-v1` |
| 可选专用滤波契约（`bandpass_notch=true`） | `spikenet2-ied-input-v1-bp0.5-70-notch50-v1` |
| 质量规则版本 | `spikenet2-quality-v1` |
| 默认候选规则版本 | `spikenet2-candidate-v1-uncalibrated` |
| 可选局部峰拆分规则版本（`split_peaks=true`） | `spikenet2-peaks-v1` |
| 模型资产（外置，gitignored） | `storage/models/spikenet2/spikenet2_v1.onnx` |
| ONNX SHA-256 | `88218a253eb9fce63eb7c8022001f46260a0211e4c5dbdb7bb5803bc2d80b801` |
| 上游权重 SHA-256 | `b709ff3be2ce964895dff2f5b8f33c6961477457481c027db2aa55bdeb20545c` |
| 生产运行时 | `onnxruntime 1.32.0` (`CPUExecutionProvider`)，零 PyTorch 依赖 |
| 默认策略 | `bandpass_notch=false`、`split_peaks=false`、阈值 `0.5`、合并间隔 `0.5 s`、抑制上限 `36` |

### 1.2 本次补齐的契约与防护缺口（基于已有草稿）
- **导出元数据补齐**：前后端 `SpikeNet2ExportMetadataDto`、JSON 与 CSV 头（`# max_suppressed_channels`）均同步携带 `max_suppressed_channels` 与 `rules_version`；旧导出 JSON 缺少上述字段时默认兼容反序列化（`36` / `spikenet2-candidate-v1-uncalibrated`）。
- **执行快照补齐**：`spikenet2_snapshot.py` 增加 `run_id` 与 `bandpass_notch`（`"已开启 (0.5–70 Hz + 50 Hz 陷波)"` / `"关闭（原始宽带）"`）；修复 `spikenet2_ied_service.py` 命中缓存复用已完成 run 时丢失 `execution_snapshot` 的问题。
- **推理输出防御校验**：`spikenet2_scan_runner.py` 在 `engine.predict_batch` 后校验长度、有限性与 `[0, 1]` 范围，异常直接终止任务且不发布 `.npz` 缓存或候选；将坏段标注收集提取为 `collect_bad_marker_intervals`，保持 `spikenet2_ied_service.py <= 400` 行。
- **严格布尔与未知参数拒绝**：`test_spikenet2_contract.py` 验证 `bandpass_notch`、`shared_reference_confirmed`、`split_peaks` 均拒绝 `"false"` / `1` / `0` / `"yes"` / `None`，且未知参数返回 422。
- **资产与数据隔离**：`git ls-files -- 下载 storage/models storage/cache "*.ckpt" "*.onnx" "*.mat" "*.npy"` 返回空；一次性评估脚本位于会话临时目录，未进入仓库。

---

## 2. 独立滤波、原始评分与缓存隔离（Phase 2）

- **官方参考等价（Task 2.1）**：`test_local_exported_onnx_runtime_equivalence_and_reuse` 通过，生产 `onnxruntime 1.32.0` 在 `.artifacts/spikenet2-repro/reference_baseline.npz` 全部参考批上满足最大绝对误差 `<= 1e-5` 与 0.5 阈值判定一致，且重复实例化复用同一会话。
- **纯模型原分与异常拦截（Task 2.2）**：
  - 全低分（`0.12 < 0.5`）→ 零候选、`valid_coverage_s > 0`、`candidate_density_per_min == 0.0`、无自动降阈值。
  - 全平输入（`all_channels_suppressed`）→ `valid_window_count == 0`、`valid_coverage_s == 0.0`、`valid_coverage_min is None`、`candidate_density_per_min is None`。
  - 异常输出（`NaN`、`Inf`、`1.2`、`-0.1`、错误长度）→ 任务状态变为 `failed`，`cache_stats()[0] == 0`，无候选发布。
- **专用滤波与断点隔离（Task 2.3）**：
  - `128 Hz` 与 `140 Hz` 请求 `bandpass_notch=true` → HTTP `422`（`SPIKENET2_FILTER_SFREQ`）；同录音 `bandpass_notch=false` 正常执行；`250 Hz`、`500 Hz` 专用滤波正常执行。
  - 原始数组不可变性：`extract_aligned_128hz_windows_from_clean_run(..., bandpass_notch=True)` 后 `np.array_equal(raw_uv, snapshot)` 为真。
  - 断点隔离：`500 Hz` `80 s` 信号中部 `[38, 40) s` 插入坏段，对坏段右侧乘以 `50x` 冲击后，左侧 `[0, 27] s` 全部有效窗分差 `<= 1e-5`；断点保护区记录 `filter_edge_invalid > 0`。
  - 非整秒选区（`20.13–55.87 s`）与分块（`15 s` vs `60 s`）在共同有效窗上误差 `<= 1e-5`。
- **缓存与快照隔离（Task 2.4）**：`bandpass_notch=false` 与 `true` 产生不同 `contract_version`、`inference_key` 和独立 `.npz` 文件；同配置命中缓存零重复推理且返回 `execution_snapshot`。

---

## 3. 候选合并、拆峰边界与审核追溯（Phase 3）

已通过自动化断言验证以下全部规则与边界：
- **平顶**：`[0.9, 0.9, 0.9]` → 取最早窗 `idx=0`。
- **强肩弱峰（双向）**：`[0.95, 0.90, 0.60, 0.70]` 与 `[0.70, 0.60, 0.90, 0.95]` → 均在谷底 `0.60` 切分，保留各自峰 `[0, 3]`，每段 `peak_score` 等于段内最高原分，弱峰不吞并强肩。
- **同分冲突与间隔边界**：中心间距 `0.5 == merge_gap_s` 合并取早；`0.75 > merge_gap_s` 拆分；`merge_gap_s == 0.0` 全部独立局部峰拆分。
- **硬断开**：无效窗（`is_valid=False`）与缺失 `window_index` 均强制断开，不跨窗合并。
- **守恒与零推理**：切换 `split_peaks` 仅创建独立候选版本（`spikenet2-peaks-v1` vs `spikenet2-candidate-v1-uncalibrated`），`sum(window_count)` 严格守恒、`valid_coverage_min` 并集完全一致、`engine.calls` 增量为 `0`。
- **缺缓存保护**：清理 `.npz` 后调用 `POST /runs/{run_id}/candidates` 返回 `409`（`SPIKENET2_SCORE_CACHE_MISSING`）。
- **审核隔离与反查**：新版本全部候选初始 `pending`，每条 `peak_score` 严格等于 `representative_window_index` 原始分且 `>= generation_threshold`；旧版本 `confirmed` 与备注保留可查。

---

## 4. WPF 交互、待应用/已生效分离与导出（Phase 4）

- 新增 [SpikeNet2ReviewViewModel.Options.cs](../../../desktop-client/BrainPlatform.Desktop/Modules/Review/ViewModels/SpikeNet2ReviewViewModel.Options.cs)，严格区分**待应用设置**与**已生效运行/版本配置**：
  - `BandpassNotch` 开关与 `LowSfreqFilterNoticeText`（`<= 140 Hz` 提示）及 `PendingFilterNoticeText`（提示须点击右下角「重新扫描」后生效）。
  - `SplitPeaks` 开关仅在已完成扫描时可用；修改拆峰/阈值/间隔/抑制上限后展示 `PendingCandidateRuleNoticeText`（明确提示「重新扫描」不会保留未应用的候选规则修改，需点击「应用参数」）。
  - 主面板 `AppliedMergeBadgeText` 与 `ModelVersionChipText` 仅反映当前已生效结果，未知 `contract_version` / `rules_version` 原文显式展示，禁止静默改写为默认。
  - 切换录音时 `ResetDraftOptionsForRecordingSwitch()` 清空全部草稿与 `ReferenceConfirmed`。
- 更新 [SpikeNet2SettingsDialog.xaml](../../../desktop-client/BrainPlatform.Desktop/Modules/Review/Views/SpikeNet2SettingsDialog.xaml)（延续圆角 `WindowChrome` 与分段胶囊样式）与 [SpikeNet2ReviewAnalysisPanel.xaml](../../../desktop-client/BrainPlatform.Desktop/Modules/Review/Views/SpikeNet2ReviewAnalysisPanel.xaml)，同步更新 [docs/algorithms/spikenet2-ied-review.md](../../../docs/algorithms/spikenet2-ied-review.md)。
- 新增 [ReviewSpikeNet2ModelOnlyTests.cs](../../../desktop-client/BrainPlatform.Desktop.Tests/Review/ReviewSpikeNet2ModelOnlyTests.cs) 覆盖上述全部状态分离、低采样率阻断、未知版本回显、切录音清理及 JSON 导出元数据/隐私字段断言。
- 注：本轮无实机桌面截图，待第 6 阶段独立验收者实机核查界面与脱敏导出文件。

---

## 5. 小样本真实脑电验证：3 份录音 × 4 组配置（Phase 5，探索性）

> **声明**：`.mat` 文件未内嵌通道名、物理单位和共同参考元数据。本验证按论文（Lin et al., *Sci Data* 2025, PMC11805897）Nihon Kohden 10–20 顺序与空间相关性核对并映射至 SpikeNet2 19 导序（忽略末列附加通道），且论文指出该批数据预先经过 `0.1–70 Hz + 50 Hz` 陷波处理。**以下仅作工程探索性对照，不代表临床准确率，亦不能替代人工参考确认。**

固定参数：区间 `[40.0, 100.0) s`（`500 Hz`）、ONNX SHA-256 `88218a253eb9...b801`、阈值 `0.5`、合并间隔 `0.5 s`、抑制上限 `36`。每份录音仅执行 2 次扫描（`bp=false/true`），各自重建 `split_peaks=false/true`。

| 录音 | `bandpass_notch` | `split_peaks` | 有效/无效窗 | 有效时长 (s) | 最高原分 | 候选数 | 复核量 (次/有效h) | 点匹配 (`±250ms`) | 区间命中 | 未匹配 | 严格阴性内 | 阴性边界 | 阴性分母 (s) | 阴性率 (次/h) |
| --- | :---: | :---: | :---: | ---: | ---: | ---: | ---: | :---: | :---: | ---: | ---: | ---: | ---: | ---: |
| `DA00103L` | `false` | `false` | 237 / 0 | 60.0 | `0.100065` | 0 | 0.0 | 0 / 2 | 0 / 2 | 0 | 0 | 0 | 44.0 | 0.0 |
| `DA00103L` | `false` | `true` | 237 / 0 | 60.0 | `0.100065` | 0 | 0.0 | 0 / 2 | 0 / 2 | 0 | 0 | 0 | 44.0 | 0.0 |
| `DA00103L` | `true` | `false` | 237 / 0 | 60.0 | `0.145183` | 0 | 0.0 | 0 / 2 | 0 / 2 | 0 | 0 | 0 | 44.0 | 0.0 |
| `DA00103L` | `true` | `true` | 237 / 0 | 60.0 | `0.145183` | 0 | 0.0 | 0 / 2 | 0 / 2 | 0 | 0 | 0 | 44.0 | 0.0 |
| `DA00102W` | `false` | `false` | 237 / 0 | 60.0 | `0.472581` | 0 | 0.0 | 0 / 15 | 0 / 0 | 0 | 0 | 0 | 28.0 | 0.0 |
| `DA00102W` | `false` | `true` | 237 / 0 | 60.0 | `0.472581` | 0 | 0.0 | 0 / 15 | 0 / 0 | 0 | 0 | 0 | 28.0 | 0.0 |
| `DA00102W` | `true` | `false` | 237 / 0 | 60.0 | `0.722312` | 4 | 240.0 | 3 / 15 | 0 / 0 | 1 | 0 | 1 | 28.0 | 0.0 |
| `DA00102W` | `true` | `true` | 237 / 0 | 60.0 | `0.722312` | 6 | 360.0 | 5 / 15 | 0 / 0 | 1 | 0 | 1 | 28.0 | 0.0 |
| `DA001005` | `false` | `false` | 237 / 0 | 60.0 | `0.000964` | 0 | 0.0 | 0 / 0 | 0 / 0 | 0 | 0 | 0 | 60.0 | 0.0 |
| `DA001005` | `false` | `true` | 237 / 0 | 60.0 | `0.000964` | 0 | 0.0 | 0 / 0 | 0 / 0 | 0 | 0 | 0 | 60.0 | 0.0 |
| `DA001005` | `true` | `false` | 237 / 0 | 60.0 | `0.055358` | 0 | 0.0 | 0 / 0 | 0 / 0 | 0 | 0 | 0 | 60.0 | 0.0 |
| `DA001005` | `true` | `true` | 237 / 0 | 60.0 | `0.055358` | 0 | 0.0 | 0 / 0 | 0 / 0 | 0 | 0 | 0 | 60.0 | 0.0 |

### 关键观察与异常说明
- **区间标注冲突**：三份录音全文均无未配对 `!start`/`!end` 冲突，也无重叠 `Non-IED` 冲突片段（`0`）。
- **零检出与真实分数波动**：默认 `bandpass_notch=false` 下三份均在 0.5 阈值下为 0 候选（`DA00102W` 最高分 `0.472581` 接近阈值）。
- **实验滤波影响**：开启 `bandpass_notch=true` 后三份最高分均有上升（`DA001005` 从 `0.000964` → `0.055358` 仍远低于 `0.5`，无阴性触发；`DA00102W` 从 `0.472581` → `0.722312`，检出 4 条 / 拆峰 6 条，命中 3 / 5 个 `!` 标注点，另 1 条未匹配且 1 条跨 Non-IED 边界）。
- **结论边界**：实验选项**保持默认关闭**；上述样本量（3 × 60 s）极小且源数据参考与单位未独立证实，严禁据此宣称性能提升或转默认。

---

## 6. 验证命令与文件规模检查

| 检查命令 | 结果 |
| --- | --- |
| `backend`: `..\backend\.venv\Scripts\python.exe -m pytest tests/test_spikenet2_backend.py tests/test_spikenet2_contract.py -q` | **27 passed, 0 failed**（2 warnings，31.15 s） |
| `backend`: `..\backend\.venv\Scripts\python.exe -m pytest tests/test_backend_responsibilities.py tests/test_algorithm_runtime_architecture.py -q` | **62 passed, 0 failed**（28.15 s） |
| 根目录: `dotnet test desktop-client/BrainPlatform.Desktop.Tests/BrainPlatform.Desktop.Tests.csproj -c Release --filter FullyQualifiedName~SpikeNet2` | **19 passed, 0 failed, 0 skipped**（632 ms） |
| `backend\.venv\Scripts\python.exe backend/scripts/check_file_sizes.py` | **通过**（0 未登记超限；已将 `RebuildMaxSuppressedText` 迁至 `Options.cs`，`Presentation.cs` 回落至 `<= 400` 行） |
| `git diff --check` | **通过**（无空白错误） |
| `openspec validate harden-spikenet2-model-only-review --strict --no-interactive` | **通过**（`Change 'harden-spikenet2-model-only-review' is valid`） |
| `git ls-files` 敏感资产检查 | **0 泄漏** |

## 7. 独立验收（Phase 6）

**初验 FAIL，修复复验见第 8 节。** 6.1 原分与审核归属 PASS。6.2 数据复核通过，初验发现以下两项导出缺陷。

- 重跑 SpikeNet2 后端 27/27、WPF Release 19/19 和 OpenSpec 严格校验通过。抽查测试接口 JSON 候选原分与代表窗完全相等，低分、全无效及新旧审核隔离测试通过。未发现生产融合、重标定或自动调阈值。
- 以真实 MAT 波形按既有单位及通道假设接入生产扫描器和冻结 ONNX，复核第 5 节 12 行。DA00102W 滤波组从更长扫描中截取相同完整窗，默认合并 4 条、拆峰 6 条，点匹配 3/15 和 5/15。另在 [10,1092) s 上复现 4325 窗、覆盖 124/372 点、默认合并 107 条。窗口覆盖与代表点匹配口径不同。
- **P1 版本覆盖分母错误**。临时 SQLite + TestClient，250 Hz 8 秒测试信号前 4 秒 F7 与 Fp1 相同，阈值 0.2、间隔 0.5 秒、拆峰开。上限 36 时为 8 秒；上限改 0 后 JSON/CSV 均为 8 秒与 0.0791666667 分钟（4.75 秒）。spikenet2_export.py 从 run 取秒、从 version 取分钟。应从候选版本表读取两项，补测有部分覆盖、零覆盖、默认版本和历史版本。
- **P2 缓存清理后无法从设置导出**。后端清缓存后历史导出 HTTP 200。Release WPF 设置窗口离屏渲染，使用测试客户端模拟 completed + 有版本 + 空 WindowScores，CSV/JSON 均 IsEnabled=False。应将导出可用条件与 CanRebuildCandidates 分开，验证清缓存后仍可导出、重建不可用。
- 已核对待应用提示并触发“应用参数”验证局部峰拆分回显。离屏测试未覆盖真实桌面保存对话框和完整录音交互。修复后复核上述两条及实机脱敏导出和截图，再确认 4.3、6.2。

## 8. 导出修复复验

- P1 PASS。JSON 与 CSV 从同一候选版本读取覆盖秒数和分钟数。清缓存后两个历史版本保持 8 秒，严格版本为 4.75 秒（0.0791666667 分钟）。零有效覆盖的 JSON 为 0 秒、分钟为空。无需修改数据库或重新推理；此前受影响的导出文件需重新导出。
- P2 PASS。Release 设置窗口离屏加载测试客户端，模拟逐窗缓存缺失后刷新，导出 CSV / JSON 均可用，应用参数禁用。切换至无结果录音后禁用导出。
- 后端定向测试 27/27、WPF Release 20/20。复用原有后端生命周期测试及其数据库夹具，未新增独立测试脚本。4.3、6.2 仍待真实桌面保存文件、核对与截图。
