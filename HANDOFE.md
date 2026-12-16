# Brain Platform 交接文档

更新时间为 2026-12-16（Asia/Shanghai）。

## 当前任务与接手入口

当前主线是把 WPF「数据回溯 → 3D 源定位（模板）」从录音、所选导联、离线预处理到 sLORETA 求解和皮层显示验收成一条链路。用户明确要求**保留目前的头模、MRI 资产及显示外观**，修复范围集中在求解、版本契约、并发和耗时。Python 继续使用 **3.12.0**，Windows x64 后端对本机 WPF 供给结果。

工作区为 `D:/AI/EEG-platform`。最近核对的 HEAD 为 `0ea4a578`；本轮 3D 溯源收口改动尚未提交。本轮不修改求解公式、头模或 MRI 坐标链。接手先看 `git status --short --branch`、[工程开发契约](docs/工程开发契约.md) 和 [OpenSpec 任务](openspec/changes/build-template-eeg-source-localization/tasks.md)。

## 已完成的修复

| 问题 | 根因与处理 |
| --- | --- |
| 选 AVG 并开启 ICA 后报拟合指纹不匹配 | 审查与分析曾在不同滤波范围或坏段处理范围上生成指纹。现在按有效拟合带、导联快照、通道顺序、陷波和有效样本掩码匹配。采用同一配置时，1–50 Hz 审查和 1–40 Hz 分析可以复用有效输入相同的 ICA。ANT AVG 与 POP AVG 是不同的导联快照，切换后应按当前快照审查，失配返回结构化 409。 |
| 科学门禁未开放 | 求解器已经到 v2，资产清单和批准摘要仍是 v1。已对齐 `source-localization-v2-full-window-summary`、清单与批准报告。仿真重跑写入候选报告目录，显式激活已固定摘要的证据才会更新生效清单。相关文件的换行规则已在 `.gitattributes` 固定。 |
| 后端已返回数据，WPF 报「表面或结果身份不兼容」 | WPF 校验 `provenance.display_contract = template-source-full-window-f32-v1`，并核对当前已确认的 `source-localization-v2-full-window-summary`、求解模型、网格、坐标、半球、单位、导联及 ico-6 显示映射身份。 |
| 并发估计偶发 HTTP 500，MNE 报 `src ... got None` | MNE 准备逆算子副本时会临时修改共享的 `src`，只锁住缓存构建无法避免竞争。现在应用层串行保护每次逆算子应用，等锁期间支持取消。 |
| 全时段平均算得慢，反复输出 SSP | 20 秒窗在 250 Hz 下约有 5,000 个样本。原实现每个 128 样本批次都重新读取并校验约 242 MiB 模型资产。现按请求复用已校验的审批，发布响应或缓存前再作严格检查，保留逐批投影、全部有效样本和取消边界。 |

## 当前科学与产品口径

- WPF 源定位请求固定 **1–40 Hz 带通、50 Hz 工频陷波、250 Hz 求解采样率、SNR 3.0**。开关额外预处理时使用同一组源定位滤波参数。源定位从录音按选中的导联和处理配置准备自己的输入。ICA 审查使用的 1–50 Hz 是审查设置，这份 1000 Hz 录音的 ICA 有效拟合带为 1–100 Hz，确认后的剔除应用于 1–40 Hz 求解输入。
- POP AVG 可以使用包含 M1/M2 的 21 导平均集合。源定位保留 19 个皮层通道，并给测量数据和正向模型施加相同的 19 导平均参考投影。WPF 保留用户选择的导联。时间是录音绝对秒，后端信号用 V/float64，sLORETA 输出是无量纲分数。
- **显示帧数只控制逐帧结果。** 汇总使用全时段所有有效的重采样样本。拒绝坏段和非有限样本保留间隙，避免跨间隙滤波、插值或补零。当前求解网格为 fsaverage ico-5，每侧 10,242 顶点。报告口径为「标准模板估计，非个体 MRI 定位」。

## 进展与验证证据

- 2026-12-16 3D 溯源窄范围收口：结果 provenance 与 CSV/PNG sidecar 显式记录 ico-6 显示网格/映射身份及 NPZ 哈希、源录音 SHA-256（可用时）和后端实现版本；`preprocessing_strategy` 改为实际处理步骤摘要；WPF 只接受已确认的 v2 算法版本。阶段 6（2026-12-15）中的 v1 记载保留为历史证据，不能作为 v2 验收证据。验证：WPF 源定位定向测试 3 项通过；后端源定位 API 与 3D 拓扑合并测试 20 项通过、1 项失败（`test_topomap_3d.py:55` 的两份第三方声明文件全文一致性断言失败，当前两份文件内容不同，本轮未改许可文件）；ico-6 映射定向测试 1 项通过（15 项因筛选未运行）；OpenSpec strict 与 `git diff --check` 通过。5.6 WPF/WebView/GPU 实机验收和 6.3 冻结包断网验收仍待完成。

- 仿真报告通过 3 个随机种子 × 30 个已知源位置的预注册矩阵和 16 项检查。当前批准摘要为 `ed0386056877e436e3e67c7ccf4fec99cfb1cb840cb577695574c43a8a2a238c`。另外一次完整重跑也通过，候选位于 `backend/.tmp/source-localization-validation/`。以代码固定摘要和 [生效清单](backend/app/assets/source_model/manifest.json) 为准。
- 真实数据使用本地 1000 Hz WPF 录音 `D:/AI/Data/实验/recordings/20261001-165105_8e0c630a60d14913ae9f5c60d7b23edf`，POP 平均参考，绝对时间 10–30 秒。测试在隔离数据库里确认 ICA 成分 4、8，保留实际录音及生产确认记录。

| 场景 | HTTP / 有效帧 | 全窗峰值 |
| --- | --- | --- |
| 关闭额外预处理，12 帧 | 200 / 12 | RH #9435，16.1417 |
| 关闭额外预处理，20 帧 | 200 / 20 | RH #9435，16.1417 |
| 坏段策略 reject + 已确认 ICA，12 帧 | 200 / 12 | RH #9435，16.1894 |

- 关闭预处理的 12/20 帧汇总数组逐字节相同。性能优化前后三组数组摘要分别相同。三组并发估计约从 **50–54 秒**降至 **31–35 秒**。单次隔离试验冷启动 **15.11 秒**，相同请求命中缓存 **0.38 秒**。重复 SSP 日志属于分批平均参考投影，判断卡顿用请求 ID 和完成日志。
- 后端 ICA 与 API 定向回归 24 项通过，性能修复后门禁/API 定向回归 14 项通过，两组有覆盖重合。WPF Debug 构建成功，Release 源定位相关测试 4 项通过。文件规模检查、OpenSpec strict 和 `git diff --check` 通过，文件规模脚本仍列出超过软上限的既有目录项。
- 会话末尾重新查到 8000 端口的本地后端启动时间为 10:27，晚于性能代码落盘时间 10:23。同一 WPF 录音随后在后端日志有两条源定位 HTTP 200（约 18.3 秒、14.6 秒）。新版桌面构建已启动。两种预处理场景在真实 API 上已验证，**尚未在同一桌面会话逐项目视验收两种预处理的皮层着色、切帧、MRI 定位与导出**。

## 下一步计划

1. 从当前进程确认 `GET http://127.0.0.1:8000/api/source-localization/status` 返回 `SOURCE_MODEL_READY`。用同一份录音在新版 WPF 的 POP 平均参考下分别跑关闭预处理、开启坏段与已确认 ICA，目视确认网格着色、平均与逐帧切换、MRI 十字线及导出。区分界面超时、提前取消、后端报错和 WebView 不渲染。
2. 如用户仍认为首次估计太慢，先按请求 ID 分开量冷启动正向模型、整段预处理或 ICA 审查、分批逆解和显示耗时。任何减少批间开销的改动都应做整张源图逐值对照和并发/取消回归，保持头模和汇总定义。
3. OpenSpec **1.3、2.4、5.6、6.3** 仍有待办，涉及资产再分发、打包、现有 ico-6 显示映射的验收和冻结包离线试验。本地门禁通过表示可以使用本机已备资产。再分发审批当前为 `False`，冻结运行与打包仍依赖授权和独立验收。核对这些证据后再讨论归档、提交或推送。

## 接手时值得记住

- 一次排查沿同一个请求看 **门禁 → 录音与导联快照 → ICA 确认 → 求解 → 结果显示契约**。真实数据计算成功、WPF 兼容检查通过、实际画面出现，各有独立证据。
- 并发回归须包含同一个 MNE 逆算子被复用。测试必须使用隔离的录音库和 ICA 目录。已有测试曾默认连接共享数据库，源定位测试夹具现已显式指定临时 SQLite。
- 关键入口可从 [后端求解编排](backend/app/services/analysis/source_localization_service.py)、[模型门禁](backend/app/scientific/primitives/source_localization_gate.py)、[ICA 拟合身份](backend/app/services/preprocessing/ica_fit_identity.py) 和 [WPF 表面兼容校验](desktop-client/BrainPlatform.Desktop/Modules/Review/Views/SourceLocalization/SourceSurfaceCompatibility.cs) 进入。对科研或发布状态，以 [OpenSpec 任务](openspec/changes/build-template-eeg-source-localization/tasks.md) 与 [资产许可审核记录](openspec/changes/build-template-eeg-source-localization/license-audit.md) 为准。

---

## 历史交接文档（2026-11-09）

以下保留此前的 TNK 和信号预览背景。当前收尾以本文件上方的 3D 源定位状态为准。

当时的更新时间为 2026-11-09（Asia/Shanghai；该次只核对目录数量与客户端注册范围）。

本文写给没有当前会话上下文的新会话。源码、测试和 OpenSpec 是事实来源；本文件只提供工作背景和接手顺序。自动化测试通过不等于真实 EEG 录音上的人工验收通过。

## 当前基线（2026-11-09）

- 本次文档核对基于 `3070342 docs: sync review specifications and archive completed changes`；开始核对时工作区干净。提交身份仅表示本次核对基点，不代表后续 HEAD。
- 当前官方目录注册 11 个公共算法 ID：10 个独立算法加 `tnk_biofeedback` TNK 指标组。`brainbeat` 与 `brainbeat_individualized` 是两个 ID，共用 `brainbeat/` 包；TNK 内部子指标不计入公共 ID 数量。
- 算法工作区为全部 11 个 ID 注册了详情和结果处理器；Review 注册了其中 9 个，未注册 `band_ratio` 与 `peak_frequency`。逐项范围见[客户端接入状态表](docs/algorithms/review-adapter-onboarding.md)；注册存在不代表真实录音或人工验收通过。
- FAA 动态窗口默认值已对齐：省略 `dynamic_window_s` 时使用 manifest 的 20 秒默认，显式值保留；该变更已归档于 `openspec/changes/archive/2026-11-05-align-faa-dynamic-default/`。独立的 minimum-clean-epoch-ratio 决策仍未引入。
- 2026-11-05 针对该变更的验证记录：配置测试 3 项通过、OpenSpec strict validation 通过、`git diff --check` 通过。它们不代表本次重新运行、全量回归、真实 EEG 或临床验证。
- 继续工作前先检查 `git status --short --branch`、HEAD 和当前 OpenSpec changes；本文件以下 2026-10-28 内容是前一轮 TNK/信号预览工作的背景记录，不代表当前任务或工作区改动。

## 历史交接记录：TNK 流式回顾与信号预览（2026-10-28）

当时主线是完善脑电回顾与 TNK 按需分析的流式体验，同时保证波形显示在降采样时不遗漏尖峰等瞬态，并继续维护统一的通道、电极位置和导联关系配置。

### ANT-Amplify 三个时序指标迁移（2026-10-28）

已将 `ANT-Amplify/eeg-process-main` 中的三个指标接入 TNK 内部子指标边界：

- `tnk_crimson_meditation`：Fz、V/µV 转换、250 Hz、2–45 Hz 与 58–62/48–52 Hz 递归滤波、5 秒 TFLite 窗口、输出 index 2、20 点平滑。
- `tnk_zenlite_calmness` 与 `tnk_zenlite_awareness`：Fz、256 Hz、1200 点 TFLite 窗口、输出 index 0/1、10 点平滑。
- `tnk_zenlite_spectral_relaxation`：复用 Zenlite 预处理，保留 FFTPACK 幅值代理、频带边界、`alpha/(beta_low+beta_high)` 映射和 10 点平滑。

新增 `backend/app/algorithms/tnk/legacy_dsp.py`、`legacy_models.py`、`legacy_biofeedback.py`、`legacy_runtime.py` 和两个模型资产。原始输入通过 `load_time_series_source()` 读取，带 recording/montage 身份、样本边界、通道顺序和 V/float64 契约；神经网络依赖是延迟加载，模型缺失或校验失败返回 `TNK_MODEL_UNAVAILABLE`。公共算法目录仍只有 `tnk_biofeedback`，这四个 ID 只出现在组内 dispatch、evidence 和 provenance。

已通过：模型 SHA-256/资产身份与实际 TFLite shape smoke test、重采样跨 chunk 一致性、频谱放松度映射、warm-up/单位失败、内部子模块清单和 typed raw-source provenance 测试；新增迁移测试 8 项，锁定依赖环境下 TNK/信号源 focused tests 为 94 项通过、1 项跳过。完整真实录音 parity、WPF 人工验收和 OpenSpec 5.2/5.4 仍未完成，不能据此声称与 ANT 实时流完全等价。更宽的 catalog 回归仍有两条既有断言与当前工作区不一致：RBP 已是 v3 多通道实现，而测试仍期待 v2；官方 catalog 已含 `tnk_biofeedback`，而测试仍期待只有九个旧算法。这两条没有归因于本次时序迁移。

共享流与调度修复（2026-10-28）：确认旧的 TNK group 对四个 ANT 时序子指标分别重建读取/预处理，且统一 4 秒窗口会让 Crimson 的 5 秒 warm-up 永久不可用。新增 `TnkLegacyStreamBundle` 后，同一 TNK replay session 只读取新追加的 raw Fz 样本；Crimson 和 Zenlite 保留各自 250/256 Hz、滤波和模型契约，Zenlite 平静度、觉察度和频谱放松度共享一条 Zenlite 流及一次模型推理。bundle 随 replay checkpoint 深拷贝，seek/上下文变化会重置；TFLite 推理句柄在 checkpoint 间共享并串行保护，避免复制 native interpreter，滤波/历史/平滑状态仍独立复制。`group.py` 当前约 631 行，已在 `docs/code-size-policy.json` 登记为高风险拆分项，后续应抽离 manifest/输出契约或 legacy stream orchestration。

播放调度的确定性问题是：WPF 每秒提交一个最新目标，但活动窗口必须保持完成，不能因为游标前进就取消；最新目标只替换尚未开始的排队项。这样 TNK 的状态推进不会被订阅清理转换成 `WINDOW_NO_ACTIVE_SUBSCRIBERS`，历史取消窗口仍由观察器的显式重试路径恢复。该修复已通过自动化测试，但真实 WPF/录音上的卡顿和滞后仍未测量，不能据此声称已经完全解决。

WPF 展示入口已补齐：公共算法列表保留一个可选择的 `tnk_biofeedback`（结果类型显示为“TNK 指标组”，类型筛选增加“TNK 指标”）；进入 TNK 详情后新增“ANT 时序指标”页签，展示 Crimson 神经网络冥想度、Zenlite 平静度、Zenlite 觉察度和 Zenlite 频谱放松度。页签只投影后端返回的时间、数值、单位和不可用状态，不在桌面端重算科学指标。相关桌面 focused tests 3 项通过；当前仍未做真实 WPF 人工验收。

按需请求诊断（2026-10-28）：用户日志中只有 1 次 `POST /api/analysis-windows/ensure`，但同一个 TNK `delivery_id` 有约 35 次 `GET /api/analysis-windows/playback/.../events?after_sequence=0`；每个 HTTP 请求在日志中同时出现应用请求日志和 Uvicorn access 日志，因此不是 70 次科学分析。根因是进入按需模式时提前启动事件消费循环，空缓冲仍每 200 ms 轮询。现已改为首次 TNK 播放目标排队时才启动消费循环；游标停住时不再空轮询。播放期间的事件轮询仍保留，OpenSpec 4.3 的真实录音请求负载与延迟测量尚未完成。

本轮工作区的直接改动集中在“信号预览完整性和阶段诊断”：后端原有均匀步长采样字段保持兼容，新增每个显示桶的最小/最大值摘要；桌面端在原始折线后面绘制可选的显示桶范围包络；后端增加按 request_id 关联的可选阶段耗时日志。目标是防止显示抽稀把瞬态完全跳过，并能区分源数据准备、窗口切片、显示投影和总请求耗时。

## 已完成

### 通道配置未保存状态

- 草稿只有在与已保存基线存在差异时才报告 `HasUnsavedChanges`，保存后会推进基线，再次编辑会重新变脏。
- 详情页返回、主导航切换和窗口关闭共用 `ChannelDraftLeaveGuard`。
- 有未保存修改时提供保存、放弃、取消；取消或保存失败会保留草稿并阻止离开。
- 修复了空 REF/GND 位置在编辑时载入默认坐标、导致刚打开就被误判为已修改的问题：比较时将基线空值按默认模板坐标归一化。
- 相关测试已覆盖保存、放弃、取消、保存失败、未修改直接离开，以及字段/电极位置/启用状态恢复到基线。
- OpenSpec 变更 `openspec/changes/track-unsaved-channel-configuration` 的任务已完成并通过严格校验。

### 电极和导联基础能力

- 已接入统一的电极位置解析、ANT 配置关联、手动位置覆盖、默认模板重置、REF/GND 位置以及导联方向展示。
- 标准位置来源应继续以 MNE/后端位置服务和项目统一通道配置为依据，不能在桌面端重新维护一套独立坐标表。
- 已有电极位置和导联方向相关测试；不要因为截图看起来异常就直接修改坐标，先核对模板、坐标系、通道顺序和当前 recording/montage 身份。

### TNK 流式回顾基础

- 已有提交 `8426062 Implement streamed TNK playback and electrode mapping`，后续提交 `1db231a fix: stabilize EEG electrode mapping and TNK playback`。
- 已实现 TNK 中间帧事件、按窗口身份合并、顺序投递、去重、过期会话丢弃、历史追加、滞后显示和回顾播放生命周期解耦的基础结构。
- 当前 OpenSpec `openspec/changes/stream-tnk-review-analysis` 中第 1、2、3 节和 4.4 已完成；4.1、4.2、4.3、4.5、4.6、4.7 仍未完成，因为真实录音配对测量和人工验收尚未完成。
- OpenSpec 现已记录 ANT session stream、子指标 warm-up 和播放中止旧 replay 的语义；`stream-tnk-review-analysis` 的 3.8 与 3A.1–3A.3 已完成。

### 本轮信号预览改动

- `backend/app/api/recording_signal_preview.py` 新增 `extrema_elapsed_s` 和 `channel_extrema` 响应字段。字段使用 µV，时间为秒，范围时间使用每个显示桶的中心时间。
- `backend/app/services/recording_signal_preview.py` 保持原有 `elapsed_s`、`channels`、`display_stride_samples` 不变；当发生降采样时按桶计算每通道最小值和最大值。未降采样时不额外返回包络。
- 后端通过 `BRAIN_REVIEW_PERF_DIAGNOSTICS=1` 开启 request_id 关联的阶段日志，记录源准备、窗口切片/校验、显示投影、通道数、源样本数、显示点数、步长、包络桶数和总耗时。
- `SignalPreviewContracts.cs` 增加对应可选 DTO；`SignalWaveformView.cs` 校验包络维度和有限值，并把包络绘制在原有波形线后面。包络表示显示桶范围，不表示临床事件时间。
- `openspec/changes/stream-tnk-review-analysis/tasks.md` 第 5 节 5.1–5.4 已勾选完成。

## 当前验证状态

已确认：

- 通道配置 focused tests：26 项通过。
- 桌面主项目使用隔离输出目录 `_temp_build` 构建成功，0 错误。
- `openspec validate track-unsaved-channel-configuration --strict` 通过。
- 本轮执行 `git diff --check` 未发现空白错误。

本轮信号预览相关新增测试文件包括：

- `backend/tests/test_recording_signal_preview.py`
- `desktop-client/BrainPlatform.Desktop.Tests/Algorithms/SignalPreviewExtremaProjectionTests.cs`

本次接手后的验证结果：

- `IdleTnkOnDemandSessionDoesNotStartPlaybackEventPolling` 单测通过（1/1）。
- TNK 回放契约、算法列表和 TNK 工作台 focused tests 通过（52/52），使用 `--no-build` 单进程运行，避免当前桌面进程锁定默认输出目录。
- `DynamicWindowTargetCoordinatorTests` 通过（隔离输出重建后 18/18，包含最新播放目标取消旧 active observation 的覆盖）。
- ANT legacy focused tests：chunk invariant/shared raw source/warm-up 相关测试通过；完整 group suite 仍有 `ai_edge_litert` 环境缺失和两条既有 catalog/group 契约断言待隔离，不能归因于本轮调度修复。
- 后端 `test_tnk_playback_event_contract.py` 与 `test_tnk_playback_delivery_api.py` 通过（11/11）。
- `openspec validate stream-tnk-review-analysis --strict` 通过。
- `git diff --check` 通过；仅有 Git 的 LF/CRLF 转换提示，没有空白错误。
- 构建输出仍提示预览版 .NET SDK 及 OpenTK/OpenTK.GLWpfControl/SkiaSharp.Views.WPF 的 NU1701 警告；没有编译错误。

需要后续确认：

- 后端信号预览相关测试和更宽的桌面回归仍需在不受桌面进程锁定的隔离输出目录中补跑；当前已完成的是本次 TNK 空闲轮询修复及相关桌面 focused tests。
- 流式 TNK 的真实录音配对测量、播放卡顿、结果滞后和包络视觉效果仍未完成。
- WPF 桌面人工验收尚未完成：正常播放、延迟分析、前后 seek、暂停/恢复、通道角色或配置变化、取消和投递恢复都需要验证。
- 构建仍可能出现 .NET 预览 SDK 以及 OpenTK/OpenTK.GLWpfControl/SkiaSharp.Views.WPF 的 NU1701 警告；这些不是当前构建错误，但应记录环境版本。

## 前轮工作区记录（2026-10-28；仅作历史背景）

当时工作区存在未提交改动，涉及后端信号预览、桌面波形控件、算法客户端测试和 `stream-tnk-review-analysis` OpenSpec。该状态已经过期；后续会话应以实时 `git status` 为准。

以下后续事项是 2026-10-28 留下的历史清单，不代表当前待办；新任务应依据实时代码、测试和 OpenSpec 重新确定范围。

## 前轮后续事项（2026-10-28）

1. 先查看 `git status --short`、`git log -1 --oneline --decorate` 和本文件，确认接手时的真实状态。
2. 单进程运行信号预览相关后端测试、桌面 `SignalPreviewExtremaProjectionTests` 和通道配置 focused tests；不要并行启动多个 WPF 测试进程，避免生成文件锁冲突。
3. 用同一份本地 EEG 录音、相同通道/导联配置和播放速度，分别测量仅波形与波形加 TNK 的游标 tick、请求耗时、算法滞后、队列/历史覆盖率和图表更新时间；重点确认 `latest_cancel_active` 后旧 server window 是否在 checkpoint 处结束，以及新 replay 是否补齐中间 canonical frame。
4. 开启 `BRAIN_REVIEW_PERF_DIAGNOSTICS=1` 后核对 `signal_preview_perf` 日志；把源准备、切片、科学计算、HTTP/轮询、Dispatcher、集合通知和 SciChart 绘制分开判断，不能把“关闭后端后不卡”直接等同于算法公式慢。
5. 在桌面上验证包络：尖峰落在同一显示桶内时，最小/最大范围应覆盖真实折线；放大到不降采样时不应出现额外包络；无效时间、通道键或范围数据应拒绝渲染。
6. 完成真实录音和人工验收后，再决定是否勾选 `stream-tnk-review-analysis` 第 4 节剩余任务。没有实测数据前，不要声称“卡顿已解决”或“科学结果等价”。
7. 最后运行隔离构建、相关测试、OpenSpec 严格校验和 `git diff --check`，并更新本文件的日期与验证结论。

## 经验和工程约束

- 先区分事实、推测和用户观感。截图只能说明显示结果，不能单独证明 MNE 坐标来源、通道丢失原因或算法性能根因。
- EEG 内部连续信号约定为 `(samples, channels)`、`float64`、伏特 V；信号预览 API 输出 µV；时间使用秒；通道名和数据列顺序必须始终一致。
- 降采样不能简单隔点丢弃高频瞬态。应保留每个显示桶的最小值和最大值，并把它们作为显示范围，不把包络误当成事件检测或临床标注。
- 晚到 TNK 结果必须使用自己的分析窗口时间，不能按当前游标时间追加；无效结果使用结构化不可用/缺口状态，不能填零或静默复用旧值。
- 科学计算、滤波和质量判定归后端；WPF 负责交互、展示和时间轴投影，不能在桌面端复制科学公式。
- 显示缓存、环形缓冲、原始数据持久化和算法状态不是同一个概念，修改其中一个前先确认生命周期和身份键。
- 业务文件以 400 行为软上限；超过 400 行要评估按职责拆分，超过 600 行进入高风险评审，并维护 `docs/code-size-policy.json`。
- OpenSpec 和当前源码测试证据优先于旧聊天结论。任何“已修复”都要说明是自动化验证、源码确认还是真实设备/录音人工验收。
- 不要为了修复一个页面现象另造一套电极或导联数据源；通道配置、标准位置解析、导联引用和 recording/montage 身份必须保持统一。

## 重要路径

- 信号预览后端：`backend/app/api/recording_signal_preview.py`、`backend/app/services/recording_signal_preview.py`
- 信号预览测试：`backend/tests/test_recording_signal_preview.py`
- 桌面波形契约和显示：`desktop-client/BrainPlatform.Desktop/Shared/Waveform/SignalPreviewContracts.cs`、`SignalWaveformView.cs`、`SignalPreviewExtremaProjection.cs`
- 桌面波形测试：`desktop-client/BrainPlatform.Desktop.Tests/Algorithms/SignalPreviewExtremaProjectionTests.cs`
- 通道配置：`desktop-client/BrainPlatform.Desktop/Modules/Channels/`
- 通道配置未保存状态 OpenSpec：`openspec/changes/track-unsaved-channel-configuration/`
- TNK 流式回顾 OpenSpec：`openspec/changes/stream-tnk-review-analysis/`
- 文件规模登记：`docs/code-size-policy.json`
- 隔离构建输出：`_temp_build/`
