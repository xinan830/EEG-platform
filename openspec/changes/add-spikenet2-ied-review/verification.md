# SpikeNet2 IED Review — Phase 1 & Phase 2 Verification Report

日期：2026-12-28
变更：`add-spikenet2-ied-review`
范围：Phase 1（1.1–1.5 参考模型复现与独立输入契约）+ Phase 2（2.1–2.3 ONNX 转换与数值等价验收）

## 1. 资产盘点与许可边界（Task 1.1）

- 源目录（只读，未移动/未修改）：`D:\AI\EEG-platform\下载\spikenet2_weights\`
  - 权重文件：`new_weights.ckpt`
  - 字节大小：`369,036,751` bytes
  - SHA-256：`b709ff3be2ce964895dff2f5b8f33c6961477457481c027db2aa55bdeb20545c`
  - 上游仓库：`https://github.com/bdsp-core/SpikeNet2`（Li et al., *NEJM AI* 2025, DOI `10.60508/mbxb-hn49`）
  - 上游数据来源说明（`DATA_SOURCE.md`）：`s3://bdsp-opendata-restricted/spikenet2/Models/new_weights.ckpt`（受控访问）
  - 上游许可（`LICENSE`）：**CC BY-NC 4.0（署名—非商业性使用）**
- 授权区分：
  - `local_research_approved = true`（旧本地清单值，仅作记录，不能替代独立授权文件）
  - `redistribution_allowed = false`（禁止商业使用，禁止将源码、`.ckpt` 或衍生 `.onnx` 纳入 Git、CI、安装包或对外发布物）
- Git 与打包隔离：
  - `.gitignore` 已显式忽略 `/下载/` 与 `/storage/models/`（`.tmp/`、`.artifacts/` 原已忽略）。
  - `git ls-files` 确认零 `下载/`、`storage/models/`、`*.ckpt`、`*spikenet*.onnx` 跟踪文件。
  - `backend/brain_backend.spec` 与 `build_release.ps1` 均未收集 `下载/` 或 `storage/models/`。

## 2. 独立输入契约与模型加载（Task 1.2, 1.3, 1.4, 1.5）

- 后端分层（符合 `docs/architecture/backend-module-boundaries.md` 与 `test_backend_responsibilities.py`）：
  - 纯科学契约：`backend/app/scientific/contracts/spikenet2_ied.py`
  - 纯 NumPy 输入原语：`backend/app/scientific/primitives/spikenet2_input.py`
  - 清单与资产门禁：`backend/app/scientific/primitives/spikenet2_manifest.py`、`backend/app/scientific/primitives/spikenet2_runtime.py`
  - 严格 Pydantic v2 DTO（请求/清单 `extra="forbid"`）：`backend/app/models/spikenet2_ied.py`
  - 同步 C# DTO：`desktop-client/BrainPlatform.Desktop/Modules/Algorithms/Contracts/SpikeNet2IedContracts.cs`
- PyTorch 隔离复现环境（独立于 `backend/.venv`）：`.tmp/spikenet2-repro-venv/`
  - Python `3.12.0`、`torch==2.2.2`（CPU）、`numpy==1.26.4`、`scipy==1.14.1`、`onnx==1.17.0`、`ml-dtypes==0.4.1`、`onnxruntime==1.20.1`
  - 加载方式：`torch.load(..., map_location="cpu", weights_only=True)`（成功，无需放开 pickle）
  - 架构与参数匹配：`Net1D`（`sleeplib/Resnet_15/net1d.py`）`load_state_dict(..., strict=True)`，**509** 个键，`0` missing / `0` unexpected，`first_conv.conv.weight.shape == (64, 37, 16)`，`eval()` 模式，输出已包含 `torch.sigmoid`。
- 预处理与官方 `BonoboDataset` + `CDAC_combine_montage` + `extremes_remover(20, 2000)` 逐层对比：

| 用例 | `max_abs_diff` (float32) | 结论 |
| --- | ---: | --- |
| `synthetic_alpha_60uv` | `0.0` | 通过 |
| `weak_25uv_pp` | `0.0` | 通过 |
| `artifact_mixed_2500uv` | `0.0` | 通过 |
| `shuffled_reordered` | `0.0` | 通过 |
| `real_wpfa_win0`（真实 `WPF-A` 录音 `1000 Hz → 128 Hz`） | `0.0` | 通过 |

- **上游预处理差异与待确认项记录**：
  - 官方仓库 `prediction.ipynb`、`transfer_data.ipynb` 与 `sleeplib/datasets.py` **未包含带通或工频陷波代码**，假定上游 `.mat` 数据已按临床 128 Hz µV 预处理。
  - 在真实 `WPF-A` 录音的 60 个 1 秒窗口上，本报告仅作诊断性记录（未静默套用阅图滤波）：
    - 未滤波重采样 `real_wpfa_raw_resampled`：PyTorch 分数范围 `[5.72e-06, 2.43e-04]`
    - 诊断滤波（0.5–40 Hz + 50 Hz 陷波）`real_wpfa_filtered_diag`：PyTorch 分数范围 `[2.88e-07, 1.97e-03]`
  - Phase 3 接入整段扫描前仍需基于专家标注开发集明确上游频响与后处理策略，当前步长 `32` 点（0.25 s）明确标记为 `spikenet2-candidate-v1-uncalibrated` 试验策略。

## 3. ONNX 导出与 CPU 数值等价验收（Task 2.1, 2.2, 2.3）

- 导出产物（外置、gitignored）：`storage/models/spikenet2/spikenet2_v1.onnx`
  - 文件大小：`123,109,230` bytes（单文件无外置 `.data`）
  - SHA-256：`88218a253eb9fce63eb7c8022001f46260a0211e4c5dbdb7bb5803bc2d80b801`
  - Opset：`17`；输入 `eeg_37x128` `[batch, 37, 128]` (`float32`)；输出 `ied_score` `[batch, 1]` (`float32`，已含 `sigmoid`)
  - 清单：`storage/models/spikenet2/manifest.json`（`self_test_seed = 20261228`，`self_test_expected_score = 7.960040966281667e-05`）
- PyTorch CPU vs ONNX Runtime CPU 等价结果（容差 `<= 1e-5`）：

| 批次 | B | PyTorch 分数范围 | ORT `1.20.1` (`ORT_DISABLE_ALL`) `max_abs_diff` | 阈值 0.5 命中一致性 |
| --- | ---: | --- | ---: | --- |
| `self_test_b1` | 1 | `[7.96e-05, 7.96e-05]` | `1.59e-09` | 一致（`[]`） |
| `multi_b8` | 8 | `[2.87e-05, 1.88e-03]` | `5.94e-08` | 一致（`[]`） |
| `multi_b32` | 32 | `[3.63e-05, 8.79e-04]` | `5.12e-08` | 一致（`[]`） |
| `tail_b3` | 3 | `[1.78e-05, 4.91e-04]` | `4.28e-08` | 一致（`[]`） |
| `weak_25uv_b1` | 1 | `[2.45e-03, 2.45e-03]` | `8.38e-09` | 一致（`[]`） |
| `partial_artifact_b1` | 1 | `[6.74e-06, 6.74e-06]` | `6.86e-09` | 一致（`[]`） |
| `real_wpfa_raw_resampled` | 60 | `[5.72e-06, 2.43e-04]` | `6.21e-08` | 一致（`[]`） |
| `real_wpfa_filtered_diag` | 60 | `[2.88e-07, 1.97e-03]` | `5.81e-08` | 一致（`[]`） |

- **重要运行时发现**：
  - 隔离环境 `onnxruntime 1.20.1` 在 `ORT_ENABLE_BASIC` / `ORT_ENABLE_ALL` 下对 `self_test_b1` 存在 `1.15e-04` 图融合误差，`ORT_DISABLE_ALL` 恢复为 `1.59e-09`。
  - 生产环境 `backend/.venv` 的 `onnxruntime 1.32.0` 在 `DISABLE_ALL`、`ENABLE_BASIC`、`ENABLE_ALL` 全部优化级别下均为 **`2.00e-09`**，且全量 8 组基准批通过 `test_local_exported_onnx_runtime_equivalence_and_reuse` 验收（无 PyTorch 依赖）。
- 声明支持平台与目标资源预算：
  - 平台：Windows x64 CPU（`CPUExecutionProvider`，`onnxruntime>=1.18`，当前验证 `1.32.0`）
  - 会话策略：单实例按 `(dir, manifest_sha256, onnx_sha256)` 缓存复用，任意篡改立即失效阻断
  - 批次预算：`batch_size <= 64`，进程峰值 RSS 目标 `< 1.5 GB`，单任务取消响应目标 `< 1 s`
- 仍未验证项（后续阶段负责）：
  - 本报告仅验证工程复现与数值等价，**不宣称临床检测准确率**；专家标注真值集评估见 Phase 6（Task 6.1–6.2）。

## 4. Phase 3 后端扫描、事件、存储、API 与缓存验证（Task 3.1–3.5）

- 新增模块（均满足 `<= 400` 行软上限及架构门面依赖规则）：
  - 科学原语：`spikenet2_resampling.py`（`128/200/250/300/500/1000 Hz` 精确有理比与全局相位对齐）、`spikenet2_events.py`（不跨无效窗合并、等分取最早代表窗、有效时间并集分母；无有效窗返回 `None` 密度）。
  - 持久化：`spikenet2_migration.py`（增量迁移 030，4 张独立表）、`repositories/spikenet2_ied_mappers.py`、`repositories/spikenet2_ied.py`。
  - 业务服务：`spikenet2_score_cache.py`（同目录临时文件原子发布，与 SQLite 审核记录严格分离）、`spikenet2_export.py`（JSON + UTF-8 BOM CSV 脱敏导出，默认不含自由备注/路径/身份）、`spikenet2_scan_runner.py`、`spikenet2_review_ops.py`、`spikenet2_ied_service.py`。
  - 薄路由与生命周期：`api/spikenet2_ied.py`（`/api/recordings/{recording_id}/ied` 前缀），接入 `domain_errors.py`、`main.py`、`research_workflow_wiring.py`、`lifecycle.py`。
- 验证命令结果：
  - `pytest`（`test_spikenet2_contract.py` + `test_spikenet2_backend.py` + `test_backend_responsibilities.py` + `test_algorithm_runtime_architecture.py` + `test_cache_maintenance.py` + `test_shared_compute_topology.py`）：**102 passed, 0 failed, 1 skipped**（38.83s）。
  - `check_file_sizes.py`：通过（`migrations.py` 447/450，全部新增文件 `<= 400` 行）。
  - `openspec validate add-spikenet2-ied-review --strict --no-interactive`：通过。
  - `git diff --check`：通过。

## 5. Phase 4 WPF 独立面板、审核导出与不变性验证（Task 4.1–4.5）

- 新增桌面端模块（全部 `<= 400` 行）：
  - HTTP 客户端：`Modules/Algorithms/Api/ISpikeNet2IedClient.cs`、`HttpAlgorithmClient.SpikeNet2Ied.cs`，补充 `SpikeNet2MarkerWriteResultDto`。
  - 独立 ViewModel：`Modules/Review/ViewModels/SpikeNet2ReviewViewModel.cs`、`SpikeNet2ReviewViewModel.Actions.cs`（打开面板/点击/拖动/播放均不触发扫描；完成后加载分数与候选列表后才结束 `IsScanning` 状态）。
  - 可视化与面板：`Modules/Review/Controls/SpikeNet2ScoreChartControl.cs`（白底分数趋势、灰区缺口、红点代表窗中心、绿色虚线游标、窄宽自适应 `HH:mm:ss` 时间轴、点击定位波形）、`Views/SpikeNet2Styles.xaml`、`Views/SpikeNet2ReviewAnalysisPanel.xaml`/`.xaml.cs`。
  - 宿主接线：`RecordingReviewViewModel.SpikeNet2.cs`、`ReviewAnalysisPanelKind.SpikeNet2Ied`、`ReviewPanelCursorPolicy`（独立 `FullRunLookup`）、`ReviewAnalysisCardViewModel`、`RecordingReviewView.xaml`、`ReviewSessionToolbarFactory.cs`（工具栏「事件检测 · AI 癫痫样放电检测」）。
- 验收测试结果：
  - `dotnet test SpikeNet2ContractsTests|ReviewSpikeNet2IedTests -c Release`：**7 passed, 0 failed, 0 skipped**（覆盖独立闭环零扩展调用、代表时刻说明、筛选不改总数、重建不重跑推理、重开恢复、标注去重、脱敏 JSON/CSV 导出、窄屏 320 px 渲染、切换录音隔离）。
  - `pytest`（`test_spikenet2_contract.py` + `test_spikenet2_backend.py` + `test_backend_responsibilities.py`）：**50 passed, 0 failed, 0 skipped**（新增 `test_montage_and_preprocessing_changes_do_not_alter_inference_or_trigger_rescan` 覆盖参数覆盖 `422` 拒绝、缓存复用零重跑及清缓存后逐窗分数完全一致）。
  - `check_file_sizes.py`：通过（`0` 违规）。
  - `openspec validate add-spikenet2-ied-review --strict --no-interactive`：通过。
  - `git diff --check`：通过。

## 6. Phase 6 真实录音基准与回归收口（Task 6.3–6.5）

- 真实授权 `WPF-A`（`1000 Hz`，`149.982 s`）端到端 ONNX 基准（`Windows-11-10.0.26300-SP0`，16 核 CPU，独立临时 DB/存储，**修复了 `RecordingAccessSession` 的 `sampling_rate_hz` 与 `read_samples(start, stop, channels)` 半开区间契约**）：
  - 全量扫描（`chunk=60s`, `batch=64`）：`596 / 596` 有效窗，耗时 **`4.292 s`**（**`138.9` 窗/s**），Python 峰值分配 **`61.48 MB`**，分数缓存 **`9,134 bytes`**。
  - 分块对比（`chunk=20s`, `batch=32` vs `chunk=60s`）：耗时 `5.353 s`，`full_vs_chunk_max_abs_diff = 0.0`（逐比特一致）。
  - 取消延迟：**`47.83 ms`**，取消后发布缓存文件数：**`0`**。
  - 原录音文件完整性：扫描前后 `manifest.json` 与 `samples-000001.bin` SHA-256 **完全一致**。
  - 上述短录音为早期证据，后续补验如下。

## 独立复核后的整改记录

本节更新此前验收范围。勾选状态以 tasks.md 为准。

- 读取原始电压和物理通道身份，检查源标签参考。未注明参考时需核实后勾选，明确混合参考不允许放行。模型参数仍禁止前端覆盖。
- 质量拒收来自带时长的 EDF/BDF BAD 类注释和已保存的 BAD、BAD_ 开头或“坏段”区间标记。临时显示滤波和普通 ICA 不参与。采用全局相位和 edge 延拓，旧分数缓存不复用。
- 后端 SpikeNet2 两套定向测试 21 项通过，后续新增参考确认路径通过独立样例核对。250 Hz 合成输入在 60 秒与 2 秒分块下 ONNX 最大分差为 0。临时库测试验证标定变更重算、已保存拒收排除和候选保存失败回滚。
- WPF Release 定向 7 项通过。真实 DataGrid + Dispatcher、模拟客户端轮询完成，显示两行候选，没有跨线程异常。逐窗分页读取，审核先于趋势加载，标注是最高分窗口中心点。
- 转换默认关闭科研批准，已有本地清单未改。早期 166 个基线窗口未覆盖阈值阳性，补验见下。

## 补验记录 · 2026-12-28

- 下载的 3 份 MAT 均为 128 Hz，按上游约定视作 µV，取 19 个 EEG，排除末列 EKG。按上游双极与单极拼接、20–2000 µV 幅度筛选、线性 95 分位归一化，所有有效输入逐元素一致。该检查未验证采集设备标定。
- 连续样本按 128 点窗、32 点步长得到 6537 窗，425 窗全部抑制，剩余 6112 窗最高分 0.338309。另两条事件取中心 [32,160)，ONNX 得分 0.060053 和 0.555632。标签表明确两者属于 Train，赞成票为 2/12、4/15，不能据此标定阈值或判定误报。
- 批量 64，6114 窗 PyTorch 对 ONNX CPU 最大绝对差 7.153e−7，0.5 判定一致。另用两条归一化输入做线性混合及 14 次二分，阈值两侧 ONNX 为 0.49998936、0.50012743，代表窗均为第 2 窗，中心 0.75 s。合成临界样例只验证工程行为。
- Windows x64，Core Ultra 7 255H，16 核。取 512 Hz 长 EDF 前 7200 s，MNE 按物理通道读取并调用生产扫描与候选生成，60 s 分块，批量 64。有效 28797/28797 窗，覆盖 7200 s，阈值以上 0 个。耗时 161.375 s，峰值工作集 514.37 MiB，另一次启动后 0.5 s 请求取消，0.281 s 退出，源 SHA-256 前后一致。满足预设 600 s、2 GiB、1 s 工程预算。独立模拟同规模缓存 191838 字节，从 25000 偏移读取至 7200 s。未实测整机界面与缓存联跑，原导联共同参考未独立核实，文件头滤波信息不一致，不能据此判断放电有无。
- 睡眠统计由桌面发送同录音分期快照和版本摘要，服务端校验归属及时间顺序，按有效窗并集分期，代表窗中心归类，缺口为未知期。摘要来自客户端，未独立认证。源定位仅打开可调整范围的联动编辑器，用户确认后沿用目标面板检查。WPF Release 定向 22 项通过，未代替实机验收。

## 独立评估预登记 · 6.1

本次冻结工程参照 ONNX SHA-256 为 88218a253eb9fce63eb7c8022001f46260a0211e4c5dbdb7bb5803bc2d80b801。input-v1、poly-edge-v2、128 点窗、步长 32、阈值 0.5、合并间隔 0.5 s、最多抑制 36 通道。配置尚未校准。开发集调整须新建版本，重新冻结后才能解封独立集。

训练、开发和独立测试按受试者隔离，重复记录及来源不明者排除。两名专家不知道模型输出，独立标注事件峰时与不可判读区，分歧交第三人裁决。有效区内按代表中心与标注峰时绝对差不超过 0.5 s 配对，先最大化一对一匹配数，再最小化总时差，平局按时间及事件 ID 排序。多余重复报计 FP，未匹配标注计 FN。单列未覆盖时长、未覆盖事件与不可判读区。

报告 TP、FP、FN、灵敏度、阳性预测值、每有效小时 FP 和覆盖率，零分母记缺失。按受试者重抽样 2000 次取 95% 区间，按设备、伪迹和独立睡眠标签分层。工程通过要求同一输入与掩码下最大分差 ≤1e−5、候选及代表窗完全一致、匹配统计一致。未预设临床达标线，不签署临床可用性。

最终后端定向测试 test_spikenet2_backend.py 与 test_spikenet2_contract.py 合计 22 项通过，含 HTTP 分期统计、候选总数和不重复推理断言。文件规模、差异空白及 OpenSpec 严格检查通过。未执行全量回归和离线安装。
