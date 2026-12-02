# Proposal

规划修订：2026-12-01；实施状态更新：2026-12-02。Phase 0–3 与 TNK 运行包/资产退役已落地，15/15项完成。后端最终全量1986通过/2跳过，桌面最终全量1852通过/1跳过，均无失败；窗口生命周期挂起与收口缺陷已修复。任务完成以代码与测试证据为准，不以 OpenSpec 产物存在为准，详见 `tasks.md` 与带日期的验证记录。

## Why

当前平台的 `tnk_biofeedback`（TNK 脑指标组）将多路指标打包耦合为单一五通道组（强绑 `Fz/Pz/Oz/F3/F4`），不仅导致缺物理 `Oz` 时无法复用已验证的 `(O1 + O2) / 2` 虚拟 `Oz` 方案、与独立官方算法（如 `faa`、`iapf`、`brainbeat`）形成双套实现和口径分裂，还把 `1/f`（皮质兴奋/抑制）、`HAI`（快慢波比）、冥想反馈（放松度 / 空间分布 / 节律稳定性 / 综合冥想分）及疲劳度比长期锁在 TNK 内部，无法在算法页、录音回溯和实时采集中作为独立一等公民算法使用。同时，TNK 组内还残留了不在 `设计/eeg-process-main` 参考实现中的旧 ANT/TFLite 模型（`tnk_crimson_meditation`、`tnk_zenlite_*`）。继 `iapf` 完成 1:1 复刻与科学硬化后，需要将剩余核心算法彻底从 TNK 拆出并 1:1 复刻上线，同时彻底清除 TNK 指标组与旧模型。

## What Changes

- **BREAKING：彻底清除 TNK 指标组与非参考旧模型**
  - 移除 `tnk_biofeedback` 及全部 `tnk_*` 子模块（含 `tnk_crimson_meditation`、`tnk_zenlite_*` 及其 `.tflite` 资产）、`backend/app/algorithms/tnk/`、`backend/app/tnk_reference/`、`GET /api/runs/{run_id}/tnk-workbench`、TNK 回放事件/摘要服务以及桌面端 `Tnk*` 目录页/工作台/回溯面板与相关测试。
  - **保留历史数据边界**：不删除原始录音、SQLite `official_algorithm_runs` 元数据、历史产物文件或数据库迁移脚本；对历史 `tnk_biofeedback` / `tnk_*` Run 在查询或展示时显式标记为已退役/不可用（不伪造结果、不重算或迁移旧格式）。
- **沉淀共享电极角色解析与虚拟 `Oz` 科学底座**
  - 将 `iapf` 已验证的导联公式校验（拒绝双极或名实不符导联）与方案 A 时域虚拟 `Oz = (O1 + O2) / 2` 抽为共享科学底座：原始 `V/float64` 先完成角色解析与虚拟 `Oz` 时域合成，再统一进入本平台 `1–50 Hz` 零相位带通 + `50 Hz` 陷波预处理，随后由各算法按自己的频谱范围取谱/积分；附带 `oz_source`、`source_channels`、`is_virtual_oz` 与参考公式证据。不得以两个 PSD 的平均代替时域合成。
  - 统一通道隔离质量门：未使用的电极通道出现 NaN 或质量失败时，不得导致不依赖该通道的算法不可用。
  - 提供确定性的 `IAPF` 锁定与状态化回放契约：累计 3 个合格 30 s/5 s 窗取中位数，坏窗不清空候选；锁前 `10 Hz` 只作为明确标识的非测量先验，不能显示为已个体化结果；离线按帧序推进，定位次序不改变数值。首次冷定位不能承诺最多重放 30 帧。
- **复刻列明的参考算法核心并拆分为独立官方模块**（全量接入算法目录、录音回溯、实时采集；“1:1”仅指同输入条件下的核心公式与确定性状态递推）：
  - **第一批 — `cortical_hai`（皮质/快慢波 `1/f + HAI`）**：合并为 1 个独立官方模块与 1 张卡片图表；同源复用 30 s 窗 / 5 s 步进、4 s / 50% Hann Welch PSD（±150 µV、≥75% 干净比例门），输出 `Fz/Pz/Oz(或虚拟Oz)` 及 `Pz+Oz` 合并谱的 3–30 Hz `specparam` 非周期斜率/截距，以及 `Fz/Pz/Oz(或虚拟Oz)` 原始谱 `HAI = log10(P[13,25] / P[1,8])`；不受 IAPF 寻峰门控拦停。
  - **第一批 — `faa`（额叶 Alpha 不对称，收口增强）**：保留 `official.py` 的 2 s / 50% Hann 成对 epoch `rfft`、±150 µV 成对剔除、≥10 clean epochs、固定 8–13 Hz 与 `ln(P_F4) - ln(P_F3)`；补齐 `F3/F4` 导联公式自动解析与只读徽章。现有普通静态/滚动动态默认 `discard_s=0`，时段报告默认 `12.0 s`，均显式记录；实时滚动趋势与事件结束后整段报告分开，不将二者称为同一结果。
  - **第二批 — `meditation_feedback`（冥想反馈）**：合并为 1 个独立官方模块与 1 张卡片图表（4 s 窗 / 1 s 步进，2 s / 50% Hann Welch，依赖 IAPF），同步输出 `relaxation`（放松度）、`spatial_distribution`（空间分布，含 `sd_floor = 0.02` 门限）、`rhythm_stability`（节律稳定性，10 帧历史 / 8 帧预热 `1/(1+CV)`，0.2/0.4/0.4 权重重归一化）与 `composite_meditation`（综合冥想分 `0.8*稳定性 + 0.2*空间分布` 及显式降级权重）。
  - **第二批 — `brainbeat`（脑负荷，原始 + 去 1/f 残差）**：1:1 复刻 `eeg-process-main` 的个体化 `brainbeat`（`Fz` θ / `Pz` α 相对功率 + ±150 µV 门 + log-EMA `α=0.15, warmup=3`）与去 1/f 残差版 `brainbeat_flat`（每通道 3–30 Hz `specparam` 残差谱 + 独立 log-EMA `α=0.15, warmup=3`），在同一 BrainBeat 卡片展示并明确区分当前经典版与个体化/残差版版本身份。
  - **第二批 — `fatigue_index`（疲劳度比）**：1 个独立官方模块与 1 张卡片图表（4 s 窗 / 1 s 步进，依赖 IAPF），输出 `Fz/Pz/Oz(或虚拟Oz)` 逐通道 `θ[max(4,IAPF-6), IAPF-2] / β[IAPF+2, 30]` 及逐通道 log-EMA（`α=0.15, warmup=3`）。
  - **RBP 口径核对**：保留现有独立 `rbp` 五频段官方能力，明确参考工程是四频段、1–30 Hz 分母、4 s/1 s；本平台为五频段、含 Gamma 的分母与当前目录策略，不能将两者报告为数值等价。此次不静默改写 `rbp` 契约。

### 复刻与工程适配边界

- 固定本平台 1–50 Hz 与既有陷波、单位、离线连续零相位/实时窗口局部零相位契约；参考工程短窗指标使用因果流式滤波，两者端到端输出不承诺逐位相同。
- 新模块统一遵守“原始信号 → 导联角色/虚拟 Oz → 共享科学预处理 → 算法按需截谱/积分”的顺序；算法模块不得重复执行 1–50 Hz/陷波。已发布 IAPF 的内部预处理顺序作为兼容冻结例外保留，除非另行推进科学版本与实现身份。
- 冻结参考源文件 SHA-256、依赖版本与独立合成夹具；正式运行与 CI 不依赖被忽略的 `设计/` 本地目录。
- 参考中的坏窗沿用旧值、无效输入变零、随机首分和 UI 惯性平滑不作为本平台科学值；当前窗无效就返回不可用，历史状态是否保留由状态转移契约明确声明。
- 冥想双分量都不可靠时不发布综合分；稳定性中性占位只作为预热诊断。原始与 flat BrainBeat 各自有质量/预热状态。
- 不在新算法通过各自测试前先删除唯一可用的 TNK 路径；先移除新执行入口、保住历史可读元数据，最终批次统一清理运行代码与资产。

### Non-Goals
- 本次规划与后续实施**不**修改数据库 Schema 或删除历史录音/Run 记录、历史产物及冻结证据；状态检查点为可清理的重建缓存，不依赖新增表。
- **不**引入新的第三方算法或恢复任何旧版非参考模型（如 TFLite 冥想模型）。
- **不**在 WPF 客户端实现任何信号滤波、PSD、拟合或指标公式（前端仅做展示投影、格式化与只读溯源渲染）。

## Capabilities

### New Capabilities
- `analysis/eeg-process-standalone-algorithms`: 1:1 复刻 `eeg-process-main` 的共享电极角色解析与虚拟 `Oz` 底座，以及独立官方模块 `cortical_hai`、`meditation_feedback`、`fatigue_index` 与共享 IAPF-lock/状态化回放契约。
- `analysis/live-analysis-execution`: 实时采集分析执行契约，覆盖 `cortical_hai`、`faa`、`meditation_feedback`、`brainbeat`（原始+残差）与 `fatigue_index` 的非阻塞窗口调度、导联修订号围栏、通道隔离质量门与结构化消息载荷。

### Modified Capabilities
- `analysis/official-algorithm-catalog`: 从官方目录与内建工厂移除 `tnk_biofeedback` 及全部 `tnk_*` 项；注册新独立官方算法；更新“缺少通道角色”契约以支持经公式校验的 `(O1 + O2) / 2` 虚拟 `Oz` 派生与显式虚拟来源证据。
- `analysis/official-rbp-faa-brainbeat-execution`: 更新 `faa`（补充 `F3/F4` 导联公式校验；普通静态/滚动默认 `discard_s = 0`，时段报告默认 `12 s`）与个体化 BrainBeat（对齐 `eeg-process-main` 原始版 + 去 1/f 残差版 `brainbeat_flat` 及顺序流 log-EMA 状态语义，同时保留 classic BrainBeat 独立身份和显式单窗/版本边界）。
- `desktop/wpf-official-algorithms`: 移除全部 TNK 界面与消费逻辑；新增 `cortical_hai`、`meditation_feedback`、`fatigue_index` 及增强 `faa`、`brainbeat` 在算法详情页、录音回溯卡片和实时采集卡片的只读渲染与图表展示契约。
- `desktop/tnk-recording-access`: **BREAKING** 移除 TNK 工作台相关的录音访问与注册校验需求（工作区单一 `RecordingSessionManager` 所有权继续由 Review 与独立官方算法共同遵守）。

## Impact

- **后端**：涉及 `backend/app/algorithms/builtin_modules.py`、`backend/app/algorithms/{tnk,faa,brainbeat,iapf}/`、新增 `cortical_hai` / `meditation_feedback` / `fatigue_index` 包、`backend/app/api/tnk_workbench.py`（移除）、`backend/app/services/analysis/`、`backend/app/services/live_analysis/`、`backend/app/scientific/` 及对应测试与性能/边界基线。
- **前端（WPF）**：涉及 `desktop-client/BrainPlatform.Desktop/Modules/{Algorithms,Review,Acquisition}/` 及 `BrainPlatform.Desktop.Tests/`，移除全部 `Tnk*` 视图/VM/适配器并新增独立算法详情页、回溯卡片和实时采集卡片（全部零本地 DSP）。
- **科学契约与兼容性**：新模块采用全新显式 `scientific_version` 与 `implementation_identity`；历史 `tnk_biofeedback` Run 保持不可变并显式呈现已退役不可用状态；公共 API/WebSocket 消息需同步更新版本化载荷与契约测试。
- **文件规模与治理**：严格遵守 `docs/工程开发契约.md`（业务文件 400 行软上限、超过需按职责拆分或在 `docs/code-size-policy.json` 登记、`check_file_sizes.py` 与 `git diff --check` 全绿）。
- **实施依赖**：现有 6 份 delta 必须与 `analysis/official-brainbeat`、`analysis/official-algorithm-execution` 等受影响主规范交叉核对；其中旧 BrainBeat 的逐窗独立、4 s Welch 与新状态方案相冲突，正式实现前必须补齐相关 delta，不能以当前 strict 校验通过代替语义核对。分批任务及放行条件见 `tasks.md`。
