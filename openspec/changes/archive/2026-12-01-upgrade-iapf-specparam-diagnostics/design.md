# Design

## Context

分析日期：2026-12-01。状态：实现与自动化收口验证完成；最终结果见 docs/validation/2026-12-01-iapf-specparam-closeout.md。动机见 [proposal.md](proposal.md)。

### 1. 已确认的范围

用户确认：保留平台统一 1–50 Hz 滤波；引入参考项目的 IAPF 估计核心和拟合图；后续确认采用后枕 ROI 与双谱拟合专用详情，动态默认 30 s / 5 s，采集保留趋势；BrainBeat、Theta/Beta 的个体化模式一起升级。拟合图进入独立算法详情和回顾 IAPF 详情，采集卡片本轮继续用趋势呈现，但计算核心同步升级。

### 2. 变更前源码核对结论（历史输入，不是交付口径）

| 位置 | 当前实际行为 | 升级涉及的职责 |
|---|---|---|
| `backend/app/algorithms/iapf/official.py` | 排除 7–13 Hz 后对 log PSD / log f 做 OLS；SavGol + find_peaks + 抛物线插值；弱峰/双峰可能退 COG | 用联合谱模型替换估计核心，保留唯一正式入口 |
| `backend/app/algorithms/iapf/compute.py` | 组装标量与证据；额外逐 Welch 子段重新估计 IAPF 并记录 INFO 日志 | 统一结果证据，取消逐子段重拟合 |
| `backend/app/algorithms/iapf/runner.py` | 单通道，谱输出 1–30 Hz；静态、动态、按需路径；动态默认 20 s / 2 s | 生成同窗诊断数据，保持调度和预处理 |
| `backend/app/algorithms/brainbeat/compute.py` | 仅个体化分支估计 IAPF；当前传入 Fz/Pz 双通道谱，由估计器在线性域平均 | 保留指标 Fz/Pz 输入；IAPF 依赖改为后枕 ROI |
| `backend/app/algorithms/theta_beta/compute.py` | 标准模式不依赖 IAPF；个体化模式用所选单通道估计 IAPF | 保持指标单通道与频带公式，个体化 IAPF 依赖改为后枕 ROI |
| `backend/app/services/live_analysis/live_scalar_algorithms.py` | IAPF、Theta/Beta 调用正式 compute；实时 BrainBeat 为 classic | 更新 IAPF 和 Theta/Beta 身份；不把 classic 改为个体化 |
| `backend/app/services/analysis/runs/run_result_serialization.py` | scalar/series 只存指标数组；point evidence 整体进入 JSON 摘要 | 需要伴随诊断产物，不能直接在 evidence 塞所有窗曲线 |
| `backend/app/services/analysis/results/results.py` | 通用 structured/window 预览依赖 `summary.structured` | 不可假设当前标量 Run 已能读取拟合数组 |
| `backend/app/services/analysis/windows/offline_window_reuse.py` | 发布逻辑依据 structured 主结果识别窗口 | 防止将附属诊断误识别成新的算法主输出 |
| `desktop-client/.../Algorithms/ViewModels/Iapf/` | 解析 value、Peak/COG、R²；动态详情保留游标释放策略 | 增加诊断投影与独立的加载生命周期 |
| `desktop-client/.../Review/Analysis/ReviewScalarProjectors.cs` | 全量 IAPF 投影只保留趋势所需字段，未保留全部拟合证据 | 保留紧凑趋势；另按 Run 与窗口读取诊断 |
| `desktop-client/.../Algorithms/Views/Shared/ScalarTrendChartStyle.cs` | Peak/COG 展示和固定 8–13 Hz 轴；存在旧“双峰回退”文案 | 保留分轨绘图；按新版原因显示，不能将全部 COG 称作双峰回退 |

表中桌面 `...` 均以 `desktop-client/BrainPlatform.Desktop/Modules/` 为前缀。实现清单使用完整仓库相对路径，不据此创建新层级。

### 3. 参考实现与本机依赖证据

- 参考核心：`设计/eeg-process-main/src/processing/iapf_estimator.py`；SHA-256：`9dca3b79c45af8ef05e65e5df4dc31da7e72605ce3c1a95f45d156e76c2bf169`。
- 图表：`设计/eeg-process-main/src/app/eeg_biofeedback.py::_render_iapf_spectrum`；测试：`设计/eeg-process-main/tests/test_iapf_estimator.py`。
- 参考核心默认是后部 ROI、多通道 PSD 平均、1–30 Hz MNE FIR、2 s 振幅注释与短干净片段吸收；这些前处理不在本次复刻范围。
- 参考应用缺依赖时会尝试 FOOOF，失败时返回 fallback 10 Hz，部分调用保留上次；这些行为不进入平台。
- 项目已声明 `specparam>=2.0.0rc6`；本机实际安装 `2.0.0rc7`。本轮只读接口探查确认 `results.get_params(..., version='fit')` 可取原始 Gaussian 参数，`results.model.get_component(..., space='log')` 可取拟合曲线。
- 重要区别：本机 `model.get_params('periodic')` 默认给 converted 参数；参考实现的 `periodic._fit` 给原始中心、Gaussian 高度、sigma。第三列不能混称同一个带宽，重叠峰高度也不能换口径后继续用原阈值。
- 接口探查曾因调用了不存在的 `ModelParameters.get_params`、无参 `get_metrics()` 而失败，已通过读取实际安装库源码定位到正确对象和签名；这不是产品测试失败，也不代表新算法已经通过验证。
- 当前仓库有多个既有未归档 change，本计划不归档或修改它们；本次记录用户明确要求的新算法升级，不借机清理其他专题。

## Goals / Non-Goals

**Goals：**

1. 建立“共享预处理与 PSD → 一次窗口拟合 → 标量和诊断 → 保存 → WPF 呈现”的完整链路。
2. 把参考数学、平台质量约束、缓存和图表时间语义分别写清，能独立审计。
3. 保持一个正式 IAPF 核心；独立 IAPF 和个体化消费者使用同一后枕 ROI 估计；消费者自身指标谱保留独立职责。

**Non-Goals：**

- 不增加 ROI 多选、全局 IAPF 锁定、跨窗平滑、峰跟踪、EMA 或额外一致性门。
- 不将 Welch 50% 改成 75%；IAPF 默认改为 30 s / 5 s，保留显式 20 s 窗和 1 s / 2 s 步长，不输出预热数值。
- 不改 PSD、RBP、STFT、FAA 的公式或质量门，也不将 TNK 独立科学契约改成普通 IAPF。
- 不复制 PyQt UI、MNE 预处理、过期配置、静默异常吞掉或 10 Hz 回退。
- 不把本轮称为精度提升、临床验证或“必然消除所有波动”；先验证行为和解释能力。

## Decisions

### D1. 分离滤波范围、谱范围、拟合范围和搜索范围

| 层级 | 本次口径 | 说明 |
|---|---|---|
| 输入 | 平台现有 V / float64、`(samples, channels)` | 保持导联投影、原始通道映射与顺序 |
| 预处理 | 1–50 Hz、现有零相位 SOS 与陷波配置 | 不附加参考实现的 1–30 Hz FIR |
| Welch | 4 s Hann / 50% 重叠 / 2 s 内部步长 | 质量合格子段在线性 PSD 域平均 |
| Welch 质量门 | 150 µV、flatline/clipping/nonfinite 等及 clean ratio >= 0.75 | ratio 是合格重叠子段比例，不伪称唯一干净时间占比 |
| 观测谱展示 | 1–30 Hz | 截取现有谱，不是再滤波 |
| 联合模型拟合 | 3–30 Hz，fixed aperiodic + Gaussian peaks | 不再排除 Alpha 区做直线拟合 |
| Alpha 搜索 / CoG | 7–13 Hz，包含端点 | 不因趋势轴为 8–13 Hz 而截断估计值 |
| 趋势显示轴 | 8–13 Hz | 7–8 Hz 有效数值仍可读 |

不全局替换 `ANALYSIS_CONTRACT['aperiodic_model']` 以免影响其他消费者；新版拟合常量由 IAPF 包持有，manifest 与 provenance 从该处读取。

### D2. 用已安装模型复刻参考数学，显式区分参数含义

固定参数：`aperiodic_mode='fixed'`、`periodic_mode='gaussian'`、`peak_width_limits=[1.0, 8.0]`、`max_n_peaks=4`、`peak_threshold=1.5`。预先确认算法默认值并写入快照，避免依赖版本默认值漂移。

每次调用新建局部模型。优先使用本机已证实的公开入口：

- `model.results.get_params('periodic', version='fit')`：Gaussian CF、height、sigma；无峰统一规范化为空列表。
- `model.results.get_params('aperiodic', version='fit')`：offset、exponent。
- `model.results.model.get_component('full'/'aperiodic', space='log')`：log10 曲线。
- `model.get_metrics('gof', 'rsquared')` 与 `model.get_metrics('error', 'mae')`：检验结果必须是单个有限标量。

不直接照抄参考代码对 `_fit`、`_ap_fit` 的私有访问。实现前增加库接口契约测试，确认所支持安装版本能提供同一含义；不支持时显式失败，不降级到旧算法。

决策顺序：

1. 先保留已有 PSD 质量失败；不进行拟合。
2. 校验频率轴形状、有限性、单调与均匀间距，PSD 形状与单位；负值或非有限值显式失败，全零谱不制造拟合。
3. 对合法非负 PSD 按参考下限 `1e-20 V²/Hz` 取正以允许 log10；记录 floor 值及触及下限的 bin 数，不把非法负值修成有效输入。
4. 3–30 Hz 联合拟合；模型或输出非法返回明确拟合失败。
5. 按参考顺序过全局门：R² >= 0.80，再 MAE <= 0.20；等于边界通过。MAE 是 log10 PSD 空间，不是微伏误差或相对误差百分比。
6. 从中心在 7–13 Hz 的原始 Gaussian 列表选择高度最高的峰；高度 >= 0.20 采用 CF，source=`peak`。高度相同时采用固定顺序，保证可复现。
7. 否则用 `max(P(f)-10**aperiodic_log10(f), 0)` 的线性正残差权重计算 7–13 Hz CoG；权重和有限且 > 0，并同时要求 Alpha 最大 log10 背景超额 >=0.05、正残差和/背景和 >=0.02，source=`cog`。
8. 两者都不可用返回 `no_peak_no_cog`；模型失败从不返回 10 Hz、零值或上次结果。

去 1/f 展示曲线为 `log10(P(f)) - aperiodic_log10(f)`，不能用它代替线性残差权重算 CoG。Alpha residual ratio 为正线性残差在 7–13 Hz 的和除以 3–30 Hz 的和；分母无效返回 null。

参考 peak quality 仅诊断：使用 Gaussian 高度诊断阈值 0.10、Peak/CoG 差阈值 1.0 Hz；与采用峰的高度阈值 0.20 分开命名。差异过大或质量标签为 weak 不额外拒绝已经通过采用门的峰。

明确移除旧版 residual prominence ratio、width bins、raw support、20% excess、三有效 bin 和双峰优势比对新版采用规则的影响。新 Gaussian 高度不复用 `peak_prominence_ratio` 字段。可报告多个候选峰，但不保留旧“双峰自动回退”的判定。

**取舍：**最终实现增加 0.05 log10 与 0.02 相对超额两项 CoG 证据门，防止近乎纯 1/f 的数值正残差被采用。这是本项目明确记录的科学策略，非参考项目原规则或临床标准；纯 1/f 拒绝有回归测试，CoG 仍只能标为回退。

### D3. 保留唯一估计入口，明确下游输入和版本

`estimate_iapf` 继续是正式入口；`compute_iapf` 只组装结果、紧凑证据与可选诊断。删除逐 Welch 子段重新估计的 INFO 诊断循环和不再需要的 `include_welch_segments=True`；保留共享 Welch 分段缓存及质量证据。

独立 IAPF、个体化 BrainBeat 与个体化 Theta/Beta 共用后枕 ROI 估计。优先同后缀 Pz+Oz，缺 Oz 时使用 Pz+virtualOz；virtualOz=0.5*(O1+O2) 在滤波后的时域合成再算 Welch，ROI 在线性 PSD 域平均。随后可退至 Oz、virtualOz、Pz 或经过公式校验的首选单通道。带公式的导联必须正输入角色一致，负输入为无负标签的硬件参考或至少两个标签的 Mean；拒绝来源不可经单通道回退重入，实时已验证 ROI 缺源则不可用，禁止仅凭名字重选。后缀分组并不证明两个 AVG 公式的真实参考相同。BrainBeat 指标仍消费 Fz/Pz；Theta/Beta 指标仍消费所选通道。频带、积分范围和分母不变；标准 Theta/Beta 和 classic BrainBeat 不拟合。

下游返回依赖版本、输入通道和聚合方式、IAPF、source、R²/MAE 及失败原因；只要不显示拟合图，就不随结果附带曲线。实时 IAPF 与实时个体化 Theta/Beta 也使用新入口，但保留实时窗口预处理与离线连续预处理的非等价说明。

建议版本映射，实施时以届时 current 清单为准并一次性一致升级：

| 算法 | 当前 | 目标 |
|---|---|---|
| IAPF | `official-iapf-v6` / runtime v10 | `official-iapf-v7-specparam` / `iapf-runtime-v12-specparam-posterior-roi` |
| Theta/Beta | `official-theta-beta-v5` / runtime v5 | `official-theta-beta-v6-specparam` / `theta-beta-runtime-v7-iapf-roi` |
| BrainBeat individualized | `official-brainbeat-individualized-v1-relative` | `official-brainbeat-individualized-v2-specparam-relative` / `brainbeat-individualized-runtime-v3-specparam-roi` |
| live IAPF | `iapf-live-v2` / live-window v4 | `iapf-live-v3-specparam` / `iapf-live-window-v6-specparam-roi` |
| live Theta/Beta | `theta-beta-live-v1` / live-window v1 | `theta-beta-live-v2-specparam` / `theta-beta-live-window-v3-specparam-roi` |

Theta/Beta 两模式共用一个模块版本，因此其版本一起升级，但标准模式数值必须维持原值。classic BrainBeat、TNK 及其他频谱算法版本不升级。

### D4. 拟合结果数据契约

模块内建立显式的诊断模型/序列化规则，不用无说明的自由字典。建议 schema=`iapf-fit-v1`，字段按以下含义冻结：

| 字段组 | 内容及单位 |
|---|---|
| 身份 | Run/session、algorithm/scientific/implementation identity、channel、requested/actual range；离线秒为文件绝对时间 |
| 观测 | `freqs_hz`、`psd_v2_per_hz`、`observed_log10_psd`，覆盖 1–30 Hz |
| 拟合 | `fit_freqs_hz`、`aperiodic_fit_log10`、`model_fit_log10`、`flattened_log10_psd`，覆盖 3–30 Hz |
| 参数 | offset、exponent、`model_r2`、`model_mae_log10`、全部候选 Gaussian CF/height/sigma |
| Alpha | `peak_hz`、`peak_height_log10`、`peak_sigma_hz`、`cog_hz`、`cog_minus_peak_hz`、`alpha_residual_ratio`、`peak_quality` |
| 状态 | adopted value/source、scalar quality、fit availability、gate reason、shared source quality、floor bin count |
| 环境 | specparam/NumPy/SciPy 版本、模型设置和处理范围 |

log10 观测/模型值采用以 `1 V²/Hz` 为基准的说明；flattened 为无量纲 `log10(P / background)`。不伪称 dB、µV 或 µV²/Hz。若另显示 converted bandwidth，必须独立字段并声明定义；本轮核心面板只显示 sigma，避免歧义。

谱不合格但尚无可信 PSD 时所有拟合/观测曲线均明确为空；有观测谱但拟合失败时保留观测曲线；R²/MAE 失败仍可保留有限的拒绝拟合曲线。JSON 非有限标量变 null，缺失曲线为空并有状态，绝不伪造零曲线。

### D5. 标量主结果不变，诊断以附属数值产物保存

不把 IAPF 主输出改成 matrix/structured，也不在 `summary.structured` 下伪装一个诊断主结果；否则现有主结果分支、窗口发布和消费者可能把拟合谱误当 `iapf_hz`。

最小完整落地方式：

1. 为共享 scalar result/series 增加可选、明确类型的附属诊断载体，复用现有 axis/array/unit/window 结构；IAPF 填充它，其他算法默认没有。不建立新的通用插件系统。
2. scalar/series 序列化仍产出原 `metric` 和指标数组；伴随的曲线数组以 `iapf_fit_*` 名称进入同一权威 NPZ，摘要只放 `iapf_fit` 的 schema、轴/shape/unit、可用状态和窗口索引等紧凑元数据。
3. 动态数组按 `(window_count, frequency_count)` 保存，共享频率轴只保存一次；缺失行以掩码/可用状态配合数值缺失表示，存储可用 NaN，JSON 转 null。不得通过 NaN 行让整个有效标量 Run 失效。
4. 按已有 ArtifactStore 的 SHA-256、原子写、权威 fsync 和按窗索引存储；为 scalar 附属诊断补齐 window_ranges，使当前窗读取不解压整段。
5. 新增一个 IAPF 专用只读接口 `GET /api/runs/{run_id}/iapf-fit`；静态不传游标，动态以 `cursor_s`（文件绝对秒）选择最后已到达的窗口，沿用 SavedWindowIndex/样本取整。固定单窗响应，最多 2,048 个数值 cells，超限显式拒绝，不另加分页算法。
6. API 返回有类型的诊断响应和完整窗口身份。动态首窗前返回 `not_reached` 与空曲线；Run 不存在 404；参数无效 422；非当前/无诊断 409 `IAPF_FIT_UNAVAILABLE`；损坏产物 409 `ARTIFACT_INTEGRITY_FAILED`。这些都不改写 Run 状态。
7. 读服务放在 `services/analysis/results/iapf_fit.py`，算法只管拟合和数据意义，读取服务只管授权范围、索引、完整性及投影；API 不计算任何公式。

**为何不用现成 structured-preview 直接读：**当前 scalar Run 没有 structured 元数据，通用接口并不能直接使用。相比把所有 scalar 转 structured，增加一条明确、受限的诊断读取能力改动更集中，也不改变现有 PSD/STFT 接口。

**为何不全塞 evidence：**动态 scalar evidence 会逐点进入摘要，放曲线将造成 JSON 大小、解析和前端状态增长。单窗诊断细节与长期趋势摘要分离。

### D6. 按需、实时、全量复用的边界

- 按需 IAPF 标量仍只有 `iapf_hz`。单个按需窗口可以在已存在的 evidence extension 内返回一份按上述模型校验、受 2,048 cells 限制的诊断数据；持久化时沿现有窗口产物所有权保存，不能再拟合。
- 全段 Run 完成后，回顾拟合图优先从该 Run 的诊断读接口取当前窗，不为每次游标移动创建按需任务。全量趋势继续从 compact scalar summary 得到。
- full→preview 的算法投影必须同时校验诊断是否完整；匹配时从保存结果提取。不能仅因为 scalar 值存在就宣称曲线已复用成功；缺失时呈现诊断不可用，不触发隐藏重算。
- 不提高当前未验证的 on-demand→full 复用声明。附属诊断不得被 `OfflineWindowReuse` 当作 structured 主结果批量发布；对原有合成路径补回归。
- 实时 IAPF 和实时个体化 Theta/Beta 默认只推紧凑数值/证据，不推逐窗曲线；本轮不增加实时图表和网络负担。
- 实时 session 时间不伪装成文件绝对时间；日志保留 acquisition_session_id 和样本范围。

### D7. 图表组件与状态所有者

在 `Modules/Algorithms/Views/Iapf/` 增加唯一的双联拟合控件，以现有 SciChart/主题样式实现；独立算法详情和回顾面板复用它。观测谱、拟合、背景、flattened、Peak/COG 竖线全部消费后端数组和坐标。C# 不算 log10、残差、CoG 或拟合。

界面布局：

```text
后枕 ROI（只读实际来源） / 窗长与步长       当前窗口：start–end s
┌─────────────────────────────────────────────────────┐
│ log10 PSD：观测谱 / 联合模型 / 非周期背景  Peak│ CoG│ │
├─────────────────────────────────────────────────────┤
│ 去 1/f 谱：后端 flattened_log10_psd       Peak│ CoG│ │
└─────────────────────────────────────────────────────┘
采用值/来源 | CF/height/sigma | CoG/差值 | exponent/offset
R²/MAE | peak_quality | Alpha residual ratio | 原有质量卡/失败原因
```

静态进入拟合页直接显示用户本次请求区间的模型；动态进入拟合页显示当前已到达窗。独立详情与回顾只显示双谱拟合，不保留单通道、COG 模式下拉或动态趋势 Tab。若没有已到达窗则为空，不自动借用整段模型或未来窗。

每个 IAPF 面板只持有一份当前诊断状态及 CancellationTokenSource/请求世代标识；切窗、切通道、切录音、重跑、预处理变更、面板关闭都会清理/取消。旧响应同时校验 Run/session、通道、窗口与请求世代后才可发布。

回顾与独立详情从全量结果按游标选择当前拟合窗，独立详情保留游标释放策略。采集仍显示 8–13 Hz 趋势，默认采用峰值模式：Peak 主线、CoG 回退点与 CoG 参考线分轨，所有轨迹均要求 Complete 且采用值有限；拒绝窗保留诊断但必须断线。候选峰标记不冒充已通过质量门的采用值。

### D8. 版本、缓存、依赖与文档

- 更新 IAPF、Theta/Beta、个体化 BrainBeat manifest、authority manifest、live identities、目录/预设和执行快照依赖；科学设置进入指纹，旧版本结果不命中新缓存。
- specparam 实际版本记录在每次结果 provenance。依赖接口契约以本机 rc7 为首个验证环境；实现时运行 rc6 已有冻结 TNK 参考审计，不能为迁就新版 IAPF 改写 TNK 历史哈希。
- 不因源码 API 改变而假设 `>=rc6` 未来版本都能兼容；首阶段验证现有声明的可支持范围。若需收紧依赖版本，必须同一提交同步现有 TNK 回归和部署依赖说明，不能悄悄升级其他数值库。
- 历史 Run 不重写；不新增旧格式读取器、不在运行时保留两份 IAPF 公式供切换。历史冻结证据保留，并新增新版参考证据；已有 current snapshot 只更新对应模块。
- 更新 `docs/algorithms/04-spectral-metrics.md` 和受影响能力地图；规范验收完成后同步到主 spec。未跟踪的 `设计/` 作为参考输入保留，不整仓导入或提交参考程序。

### D9. 代码责任与规模控制

| 文件/目录 | 计划改动 | 规模策略 |
|---|---|---|
| `backend/app/algorithms/iapf/official.py` | 估计入口、模型结果校验、采用决策 | 当前 134 行，目标 <400 |
| `backend/app/algorithms/iapf/` 下聚焦文件 | 拟合诊断模型与投影、必要的模型接口封装 | 只按拟合/证据职责拆，不编号拆文件 |
| `backend/app/algorithms/iapf/compute.py`、`runner.py`、`manifest.py` | 证据、附属诊断、版本和加载参数 | 删除逐子段循环抵消新增职责 |
| `backend/app/algorithms/brainbeat/compute.py`、`theta_beta/compute.py` 与 manifests | 共享依赖与紧凑证据 | 不重写频带积分公式 |
| `backend/app/algorithm_runtime/contracts.py` | 可选数值诊断载体的类型声明 | 当前 401 行，先复核已有登记；类型可独立聚焦模块，禁止再堆模型大文件 |
| `backend/app/services/analysis/runs/run_result_serialization.py`、`run_analysis_executor.py` | scalar 附属数组组装 | 当前 169 / 124 行；保持与算法公式无依赖 |
| `backend/app/services/analysis/runs/artifacts.py`、`windows/` | 索引与复用边界回归 | 当前 artifacts 337 行、offline_window_reuse 358 行，控制增量 |
| `backend/app/services/analysis/results/iapf_fit.py`、`backend/app/models/`、`backend/app/api/results.py` | 有类型的只读拟合投影和端点 | 读服务独立职责，不扩写 ResultService 成公式宿主 |
| `desktop-client/BrainPlatform.Desktop/Infrastructure/` 与所属算法 Contracts | HTTP 读取入口、响应模型 | 沿现有客户端模式；视图不发 HTTP |
| `desktop-client/BrainPlatform.Desktop/Modules/Algorithms/ViewModels/Iapf/`、`Views/Iapf/` | 诊断模型、唯一加载状态与双联图 | 每个新增业务文件目标 <400 |
| `desktop-client/BrainPlatform.Desktop/Modules/Review/`、`Acquisition/Analysis/LiveScalarPresentation.cs` | 回顾接入、live 证据/文案同步 | 保留各工作区状态所有权 |

所有新增/超限文件运行 `check_file_sizes.py`；任何 >400 行新增评审，>600 行给职责与后续边界。不压缩换行过门禁。

## Risks / Trade-offs

- [采用结果改变] → 这是科学版本升级，不能当纯性能或 UI 改动；对比同一 PSD 的旧/新结果并解释差异，不要求与旧公式相等。
- [COG 证据门是项目策略] → 记录两项超额阈值和 fallback 标签；纯 1/f 拒绝不代表所有噪声均被识别。
- [参考代码宽度/峰高含义混淆] → 使用 fit 参数版本并显式 sigma/log10 height；加入重叠高斯与带宽语义测试。
- [拟合门不是可信度或临床有效性] → R²/MAE 仅反映模型拟合，不把它们显示为准确率；不承诺新模型必胜旧模型。
- [性能回退] → 一窗一次 fit、按需读取产物、live 不推曲线；分别测读取、PSD、拟合、落盘、投影和端到端耗时。
- [混合标量与诊断破坏复用] → scalar 主结果保持；诊断独立 namespace；覆盖 full/on-demand/combined 和存储失败的回归。
- [模型库 API 与浮点差异] → 固定参考环境及容差，记录依赖版本；独立参考不调用生产 estimator；TNK 冻结证据不改。
- [不同预处理/输入无法逐样本复刻参考应用] → 只对“相同 PSD 输入”做核心数值对照；不把参考整段 pipeline 输出作为等价承诺。
- [快速拖动旧结果覆盖] → 一个面板一个当前状态；请求身份/取消双保护，缺失曲线不保留旧窗。

## Migration Plan

1. 首先完成新诊断载体/接口和兼容测试，记录当前预处理与标准模式数值基线；此时不激活新算法。
2. 实现核心和单窗诊断，用独立拟合参考通过数值/异常/并发验证，再一次性切换相关 current 版本。
3. 接上产物保存、当前窗读取、缓存/复用和 WPF；同一部署发布后端与桌面端，重启后使用新身份计算。
4. 不做数据库迁移，不删除录音、旧 Run、用户设置或既有缓存；旧缓存因身份不再命中，无需为升级强制全清。
5. 只按项目现有 current-reader 策略保留历史数据。旧版本数据不可被新版图表当作新模型展示；回滚应用版本读取其本来支持的结果。
6. 出现阻断问题则整体回滚本升级代码/当前注册到旧应用版本；新版本产物仍保留原身份，不转换为旧结果。
7. 交付前记录验证报告；实施任务全部完成且实测数据真实记录后，才进行 spec 同步和本 change 的归档。

## Verification Strategy

### A. 数学与失败边界

- 以相同线性 PSD 作独立 specparam 拟合，验证 CF/原始高度/sigma、非周期参数、模型曲线、R²/MAE、CoG 和 residual ratio；不能用生产 estimate 算“预期值”。
- 构造 1/f + 单 Gaussian、双 Gaussian、弱峰/宽峰、无峰、纯背景、Alpha 端点、近常量谱与噪声样本。
- 严格覆盖 R² 的 < / = / > 0.80、MAE 的 < / = / > 0.20、Gaussian height 的 < / = / > 0.20；Peak/CoG 分歧只影响诊断标签。
- 单独测试负 PSD、全零、NaN/Inf、频率轴乱序/不均匀/长度不匹配、缺依赖、拟合失败和并行模型隔离。
- 验证模型失败 null 与曲线可用状态独立，所有 JSON 无非有限值，UI 不回填上次或 10 Hz。

### B. 执行与消费者

- 对静态、动态、on-demand、combined 路径的相同离线窗口比较标量、source、quality、曲线和实际区间；live 对相同预处理后 PSD 比核心，不伪称与离线滤波端到端等价。
- 标准 Theta/Beta、classic BrainBeat 和非 IAPF 算法数值不变；个体化消费者新版本识别正确、公式不变、依赖失败可解释。
- 覆盖缓存身份、预设/目录、重跑、旧版本缓存隔离、产物损坏、缺窗口索引、full-to-preview 附属诊断和取消后的清理。

### C. WPF 与人工验收

- 解析模型 shape/unit/schema 与 nonfinite/null；视图开关不重算，动态首窗前为空，当前拒绝窗不显示上次拟合。
- 快速切窗/通道/录音、重复卡片与独立弹窗、面板关闭时晚响应均不得串图；编译验证 BAML 与绑定。
- 自动化验证后枕 ROI 徽章、双图谱坐标与来源、拒绝状态，以及采集默认采用值轨迹；真实录音人工图表与硬件验收本轮未执行，单独披露。

### D. 性能验收与门禁

- 180 s 与 30 min 固定录音/固定合成输入分别记录冷算和读取；180 s 默认 30 s / 5 s 应有 31 个完整窗口，30 min 为 355 个完整窗口，完整记录预处理、PSD、fit 次数/总耗时、主产物和附属索引写入耗时、读取 P50/P95、峰值内存。
- 必须证明 fit 调用次数等于实际需要拟合的窗口数，单窗读取为 0 次新 fit；诊断读取不读原始 EEG，只取当前 chunk 和共享轴，但仍解析 Run JSON 并构建窗口边界，32 项索引缓存不构成 O(1) 保证。
- 目标：在同一机器上热读 P95 <=200 ms；拟合图启用造成的落盘/投影增量不超过同一新核心纯标量基线的 25%，超过则继续定位并报告，不能靠改步长或降低质量门达标。
- 数值拟合的新增成本单列，不把接口探查中的单次耗时外推为整段提速承诺；不规定跨硬件绝对冷算秒数。
- 分阶段跑聚焦测试，最终跑后端 gate、后端全量、桌面相关与全量、文件规模、diff、OpenSpec strict。已知环境 skip/failure 独立说明；不得把旧失败静默排除后宣称全绿。

### E. 科学与接口参考

- 数学迁移以本地参考核心、图表和测试为输入，并记录上述哈希；不整包复制参考项目。移植实现前核对源码来源和可复用说明，按项目已有 third-party notice 方式保留必要出处。
- 模型接口以 `backend/.venv/Lib/site-packages/specparam/models/model.py`、`results/results.py`、`results/params.py`、`results/model.py` 的实际已安装源码及签名为本轮证据；安装版本为 2.0.0rc7。
- 当前旧模型的独立参考见 `backend/tests/test_official_algorithm_independent_references.py` 与 `test_official_algorithm_numeric_reference_audit.py`。新审计保留它们对其他算法的覆盖，不能单纯改成调用新生产函数来消除失败。
