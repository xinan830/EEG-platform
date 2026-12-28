# 后端边界迁移验收记录

## G1 范围和版本

仅覆盖本批入口和职责迁移。G2–G7 另行取证。发布门禁、头模、MRI、预处理决定和求解公式未调整。

### 1.1 基线与隔离

- 基线为 `ae1011eed443cb53484d6d0230bd651ae46482ef` 加开始时的工作区。41 个变更或未跟踪文件含后端 7 个文件，涉及质量模型、质量原语、字典、对照、编排、导出及已有测试。保留桌面端与其他变更，未将干净 HEAD 当成实测基线。
- 本机私有目录 `.artifacts/backend-boundaries-ae1011ee-v1/`，下文的 JSON 均在此目录，不随仓库提交。`workspace.json`、`changes/` 保存并核对当时的修改，`files.json`、`baseline/backend/app/` 保存 526 个生产文件。原版独立进程优先从该副本导入，候选从当前 backend 导入。数据库、录音注册和工件使用隔离目录，原录音只读。
- 生产清单以仓库相对路径到文件 SHA-256 的映射排序，按 Python `json.dumps(..., sort_keys=True)` 计算摘要。基线 `2d63f656099b485fc814970c27f610528118cee854317cd8ced6cbe7e77223bb`，候选 534 个文件 `e7d61bd113aa2460315d5963dfa796bd20b62ca314d61fa07df2cfed0c329704`。57 个文件增删改，唯一非 Python 变化为算法权威清单。模型资产集合两侧均为 `bf3535a409c74257820a096224c479c891271ffa2eb97c8faa0e042fd4815a8f`。
- Windows 11 26300，Intel64 Family 6 Model 197，16 逻辑处理器，Python 3.12.0，同一虚拟环境。`MKL_NUM_THREADS`、`OMP_NUM_THREADS`、`OPENBLAS_NUM_THREADS` 未设置。依赖与线程快照 `environment.json` 摘要 `2e5257adf7904acf1f4599a053274c62a7f9108110955bd6e0caf8cb73f77c01`。使用 `server_entry` → `main`，官方由 bootstrap 装配，研究入口由 `research_workflow_wiring` 补充。
- 回退时先对照 `delta.json` 确认当前哈希，按本批改动反向应用。存在并行编辑时三方合并，原有未跟踪文件从 changes 副本核对，不执行整树还原。无迁移脚本及数据回滚需求。

### 1.2 入口对账

`routes-baseline.json` 和 `routes-after.json` 递归展开 FastAPI 包含的 router，以方法和路径对照 OpenAPI。128 个 HTTP 路径共 145 项操作，另有 1 条 WS。以下模块名相对 app/api，main 指装配根。每个注册入口仅归入一行，均由 WPF、内嵌 WebView 或本地 API 客户端发起，测试使用 TestClient。输入 DTO 以快照的 operationId 和 schema 为准。

|业务|入口数|模块|输入|执行及写入|释放责任|
|---|---:|---|---|---|---|
|项目与治理|34|projects events reports audit extensions validations algorithm_presets|项目、录音键及治理请求|workspace 与 persistence，报告另含文件|用例事务结束关闭连接，文件由报告用例负责|
|录音与导出|16|recordings recording_signal_export electrode_locations|上传、路径、导联、通道身份|recordings，源登记、快照与导出文件|上传或导出任务清理暂存，访问会话关闭读取器|
|显示与回放|11|playback recording_signal_preview topomap topomap_3d|显示通道、游标、时间范围|viewer，回放会话及显示缓存|回放线程 finally 关闭访问，断连回收仍需 G6 核查|
|在线|21|live_recordings live_filters live_faa_periods|实时流、滤波和分期会话|live_analysis 和 viewer，在线状态与周期产物|在线协调器、FAA 与录音服务在 lifespan 关闭|
|预处理|9|preprocessing|原始样本、预处理配方、人工审核|preprocessing，检测、模型、决定及派生缓存|访问会话结束，删除录音时失效，持久决定保留|
|官方执行|17|algorithms runs batch_runs analysis_windows|声明、录音、区间、运行配置|analysis 与 runtime，队列、工件、动态窗口索引|run_worker.stop、动态窗服务及算力协调器关闭|
|结果读取|10|results result_scalars custom_frequency_inspection|结果、版本、工件、选区|analysis/results，读取已发布工件|索引及工件读取作用域结束|
|研究分析|16|connectivity entropy envelope_cap gaussian_hmm microstates pac specparam sleep_staging source_localization signal_quality|录音快照、预处理与目标参数|analysis，研究结果、缓存或内存导出|请求控制器结束，删除录音/维护时清理关联缓存|
|条件与批量|9|comparisons comparisons_multi research_batch|条件快照、多窗或任务集合|analysis，预览、修正记录与研究批量记录|用例事务、执行器及请求控制器|
|配准展示|1|mri_registration|模板摘要、个人与模板格点|目前由 API 协调科学配准与变换文件|同步请求释放锁，G5.2 拆分|
|宿主与维护|2|main cache_maintenance|健康检查、缓存维护请求|装配根、维护门禁及缓存清理|请求结束释放门禁，进程资源归 lifespan|

生产 Python 模块共 518 个。services 185，scientific 89，algorithms 87，api 44，models 43，algorithm_runtime 23，persistence 19，core 与 eeg_core 各 9，assets、bootstrap、definitions 各 2，另有包初始化和三个装配文件。目录级边界及六个服务子域沿用 [设计白名单](design.md)。注册清单见 `app/algorithms/builtin_modules.py`，所有 13 项均已与权威清单逐版本对账。研究用例按上表走独立服务。

`now-inventory.json` 记录 25 处显式任务、线程和线程池构造点。API 上传、导出、研究请求及上传暂存 6 处归请求；Runtime、算法、科学计算 9 处归执行作用域；研究批量与工件 3 处归用例；在线 2 处归协调器和 FAA；回放 1 处归会话；队列和动态窗 4 处归 RunWorker 与窗口服务。宿主还负责关闭计算协调器和实时录音访问。以上是职责登记，断连、进程崩溃、失败清理和压力测试留至 G6。

backend/scripts 37 个 Python 文件中有 28 个脚本声明 main 入口。由开发者或构建流程触发，进程持有临时资源，输入和写入范围如下，余下 9 个是辅助模块。

|职责|脚本名（省略 .py）|输入与结果|
|---|---|---|
|资源构建与检查|build_allen_brain_cortex、build_fsaverage_pial_cortex、build_source_model_assets、verify_source_model_bundle、fit_mri_registration、prepare_individual_source|按授权读取资产或影像，输出独立模型、变换或检查报告|
|录音验证|audit_recording_algorithms、real_recording_regression、run_source_localization_real_trial、validate_research_recording、verify_band_source_localization、verify_offline_preprocessing|读取指定数据，写本机私有报告或基线|
|性能与策略|benchmark_long_recording_rbp、benchmark_spectral、validate_official_algorithms_hour_scale、summarize_strategy_validation、validate_combined_orchestration、validate_on_demand_metrics、validate_on_demand_psd、validate_on_demand_stft、validate_run_execution|基准输入、调度及执行结果，写性能和策略报告|
|独立检查|capture_result_boundary、check_file_sizes、phase6_source_network_study、run_source_localization_validation、validate_display_filter_independent、validate_montage_independent、validate_spectrum_reference|源码、样例或研究输入，生成检查记录、夹具或研究输出|

### 1.3 协议和存储

- 原版和候选的 OpenAPI 完整对象一致，包含 214 个结构定义。逐项比较路由、13 份 manifest、质量评估未知录音 404 和倒置区间 422 响应。仅归一化分配的 request_id。API 摘要前缀 `b4bd13a5eeda8eb4`，路由 `634f07e6f40cc4ae`，错误 `eb3db269e49338d5`，声明 `304ab8070b397242`。
- `oldtxn-samples.json` 与 `newtxn-samples.json`。200 Hz 单通道 20 点合成回放为 info、两帧各 48 字节、completed，二进制摘要逐帧相同。另测不存在的 WS 会话返回 error 并以 4404 关闭。序列摘要前缀 `39d35e95f3ad38ee`。未把两个独立用例当作同一条连接。
- 核对 sqlite_master 93 项，结构摘要前缀 `13ecb92794492567`。两种 foreign_keys 设置均核对 PRAGMA、全表外键、DEFERRED 事务和插入后抛错回滚，隔离库快照 `ca38224448247bcd`。
- 质量评估 F3 合成 200 Hz、[2,6) s、40 Hz 低通。成功体 24 个字段、CSV 表头、JSON 证据 16 个字段及独立校验 CSV 哈希通过，低通使工频不可用原因保持，未知通道 422。导出结构摘要前缀 `c06552348ebeace6`。实际工件按下节 148 组数组对照。WPF 使用现有 HTTP、空诊断、错误与过期夹具进行契约消费测试，无人工窗口验收。

### 1.4 合成与授权录音

合成样例使用 `test_real_recording_regression.py` 的 200 Hz、36 秒、5 导、种子 431 和首段伪迹，验证原始与平均参考、静态与动态、文件篡改和结果篡改。独立的虚拟 Oz 负例同时篡改 O1/O2 来源和功率，检查器准确报告两项。对私有基线副本的 REF/IAPF 第 3 个动态窗起点增加 1 点，比较器仅报告该 start_sample 失败，见 `offset.json`。

真实输入 WPF-A，1000 Hz，149982 点、21 导，矩阵按样本 × 通道排列，V/float64。[0,30) 秒对应 [0,30000) 点，REF 与 AVG，固定 1–50 Hz 与 50 Hz 陷波，未追加人工 ICA。选导与窗口由 `scripts/regression_recording.py::scenario_config` 和 `scripts/regression_reference.py::schedule` 独立声明。每行均含两种参考与静态、动态两种模式。动态步长 1 秒。严格检查坐标、字段集合、通道顺序、失败状态、NaN、数据类型、工件、单位与来源。版本以两份相同的注册表快照为准。

|算法|通道与动态窗|原版与候选比较|
|---|---|---|
|PSD、RBP、STFT、峰频、频段比|Fz，5 秒，按原声明验证首个部分窗|20 场景一致|
|FAA|F3/F4，20 秒|4 场景一致|
|IAPF|请求 Fz，独立核算 Pz 和时域 (O1+O2)/2，20 秒|4 场景一致|
|Theta/Beta|Fz，标准模式，20 秒|4 场景一致|
|经典 BrainBeat|Fz/Pz，20 秒|4 场景一致|

1. 初始检查器读取虚拟 Oz 时误用单导频谱字段。改从持久化拟合工件校验 1–30 Hz 频率轴及 ROI 线性平均功率，同时校验虚拟通道来源、滤波、单位、质量和 Welch 设置。普通输入保留原校验。独立 NumPy FFT 与直接逐段周期图都从原始信号计算，不读取生产拟合作为期望值。
2. 初次独立重算在原版 REF/IAPF 动态窗 002 的两个拟合参数超差。该窗 FFT 与拟合输入最大差 6.46×10⁻²⁷ V²/Hz，非线性拟合后宽度差 2.49×10⁻⁸ Hz。增加逐段 SciPy periodogram 与独立 FFT 的逐导对照，再用该周期图单独拟合，使用同一 specparam 库，无法排除共享库自身偏差。未放宽容差。24 个 ROI 窗与独立谱最大差 1.29×10⁻²⁶ V²/Hz，双路径每导最大差 2.59×10⁻²⁶，拟合扩展字段最大差 0。
3. 原版隔离副本使用相同版本验证工具执行 create、compare，`reference-v3.json` 和 `self-v3.json` 均通过。候选 `candidate-v3.json` 独立核对 6,506,918 点零失败；与原版 36 场景、148 组数组、740,047 个比较点全部一致，最大绝对差 0。相对容差 1e-8，普通标量绝对容差 1e-12，密度 1e-22，原始信号 1e-18，dB 1e-8，时间轴及采样坐标严格一致。源文件校验值前后一致。
4. **严格同版本检查返回 1**。identity 共 532 项，47 项差异全部在 identity.production，包括生产文件键集合与源码哈希。依赖、参考程序和工具一致。该命令保留原语义，不能将其记成整条命令通过。本批按迁移标准分别核查身份变动与行为等价，未将候选再保存为原始基线。
5. 性能沿用任务表预算，已有一次开源会话、多窗复用和每次 ROI 解析次数断言。同机冷启动、预热后至少三次中位数、峰值内存、取消与长录音对照留在 G7。没有对所有 13 项或所有预处理条件作性能结论。

### 1.5–1.11 依赖与职责

|任务|原问题|迁移与判据|
|---|---|---|
|1.5|原有架构测试检出质量导出越层，原定向组 51 通过、1 失败|复用 AST 扫描，覆盖局部、相对、包初始化、重导出、TYPE_CHECKING、导入别名及动态字面量。无法解析的动态目标明确失败。按源行和目标报告，额外验证运行时环路和隔离进程导入|
|1.6|质量服务和导出越过科学门面|质量字典、掩码、桥接、相关和复核统一由 primitives 导出。保留用户已有的质量中心变更。HTTP 及隐私导出用例通过|
|1.7|源定位 DTO 导入含缓存逻辑的服务|频段声明和校验归 contracts/source_bands，瞬态保护与掩码归 primitives/source_window，缓存身份与响应注释留应用层。对比和验证脚本复用相同声明。频段、API 与缓存测试通过|
|1.8|BrainBeat、IAPF、Theta/Beta 运行器局部导入服务|输入上下文按协议提供 ROI 计划，串行专用源保留原串行语义。合成数据逐窗比较时间、质量、值、状态、失败详情和证据，使用 ROI 的批量路径只解析 1 次。频段比、峰频同步复用批量能力判断|
|1.9|STFT 批量服务与运行器彼此导入|服务只读物理样本、校验、保留缺口及预处理证据，算法包持有批次运算和 STFT 专属证据。验证一次打开、短窗、整批与逐窗数值、时间与证据一致，纯内存输入 4 窗均定位到 10 Hz|
|1.10|Runtime 和服务构造 HTTP 错误，模型借用算法类型，科学层读取上层类型|API 集中映射 ICA、退役和失效结果错误。IAPF 工件与通道身份归科学契约，预处理版本绑定移出 core，保留现有时间工具。新进程只加载契约时未加载 Web、服务、sqlite3 或算法实现|
|1.11|经典 BrainBeat 缺权威项，RBP 身份仍是 v7|对齐当前注册的 v6 classic 与 v9 RBP。13 个官方模块和 3 个共享原语各有一个可调用权威，另 1 个验证实现不注册。无新增运行时环|

运行时依赖采用 AST 静态解析，非纯类型边计算强连通分量。原版和候选各有三组既存环，已限制不得新增。eeg_core.primitives 与 registry 在 G4 复核，spectral 与 annotated_spectral 在 G4.3 复核，source_forward_inverse 与 source_localization_gate 在 G4.8 复核。不能据此宣称系统完全无环。

### 后续责任登记

`before-inventory.json`、`now-inventory.json` 和 `next-edges.json` 按源码位置保留清单。按包含函数首尾的物理行数统计，超过 80 行方法 111 → 110。现最长为微状态 analyze 287 行、谱分解 analyze 278 行、多窗对比 _evaluate 274 行、科学谱分解 compute_specparam_decomposition 270 行。G5.4–5.6 判定保留或按职责拆出，不以缩短行数验收。

- G4.3、4.9 和 G5.11 复核 official_algorithm_catalog 的内置清单与目录类型、results 的 PSD runner、RBP 幅值及自定义频段读取。live_analysis 下 6 个实时适配器分别核对 FAA、HAI、个体化、RBP、标量科学能力及清单。直接复用已声明的实时科学入口不等于绕过官方 Run。
- G5.1–5.2 处理 api/mri_registration.py 第 11、12 行的直接科学调用及路由持锁写缓存。G5.6 迁出两个 comparison 服务第 11 行的 FastAPI 异常依赖。
- SQL 关键词与 execute 系列调用交叉扫描得到 104 个候选，未将算法 execute 当作数据库执行。workspace 的 audit、events、projects、reports、research_subjects 共 44 处归 G5.8。recordings 的身份、导入、快照共 10 处，analysis 的两类比较、研究批量、官方批量、维护、整窗发布共 50 处归 G5.9。动态构造 SQL 仍须人工复核。
- G6 核查回放会话断连、后台读队列和会话集合释放，不以正常结束用例代替断连与重启验收。

### 执行结果与复核命令

- 19 个后端相关套件合跑 284 项通过，3 条警告。后续增加内存 STFT 与全包环路两项后，重跑架构与 STFT 三个套件共 50 项通过，含重叠用例，数量不累加。WPF Release 相关测试 35 项通过，编译有既有警告。
- 以下在仓库根执行，使用新的隔离存储目录。原始基线的 create 只能在冻结源码副本执行。保留原版工具与科学工具版本一致再比较，不能在候选工作树上覆盖基线。

## G2 阶段验收记录（2.1–2.7）

### 缺陷修复与契约统一

| 任务 | 修改文件 | 根因与变更 |
| --- | --- | --- |
| 2.1 | `backend/app/services/recordings/wpf_recording.py` | 严格校验 `StreamIndex` 为 `int`（拒绝 `bool`/`float`/`str`/`None`），并要求为 `0..N-1` 的完整无重复排列。 |
| 2.1 | `backend/app/services/recordings/recording_samples.py` | `WpfSampleReader` 改为按 `stream_index` 映射字典读取通道标签，消除乱序 `manifest.json` 造成的错列读取。确认 `recordings/` 无其余 `.channels[i]` 下标假设。 |
| 2.2 | `backend/app/services/recordings/recording_access.py` | `_open_wpf` 在构造 `WpfSampleReader` 后增加 `try / except BaseException: reader.close(); raise`，防止快照解析或包装异常泄漏 `mmap` 句柄；同时紧凑化行宽保持 454 行（低于已评审上限 455 行）。 |
| 2.3 | `backend/app/services/analysis/comparison_inputs.py`、`comparison_service.py`、`research_batch_inputs.py`、`signal_quality_service.py` | 统一改用 `SampleRange.from_seconds`、`exceeds_duration` 和 `analysis_samples` 校验边界，消除 `1e-3` / `1e-6` 宽松越界；在 `ComparisonService` `input_evidence` 与 `ResearchBatch` 冻结 `identity` 中绑定 `sample_range`。 |
| 2.4–2.6 | `backend/tests/test_recording_access.py`、`test_analysis_input_validation.py`、`test_eeg_comparisons.py` | 复用既有测试文件补充缺测/缺口（`missing_value` + `source_gap`）、源变更失效与句柄关闭、多采样率 ULP/窗口边界、参考/别名/双极拒绝、最低时长 `-1` 样本阻断、跨入口快照一致、陈旧 `preview_digest` 409 与失败隔离回归。 |

### 真实录音入口差异表（`WPF-A` / `rec_f24c39d98899`，1000 Hz，`system-ant-ref`，只读隔离执行）

| 入口 | 请求区间 (s) | 实际样本 `[start, end)` | 通道数 | 参考 | 单位 | 与原始一致 / 差异说明 |
| --- | --- | --- | ---: | --- | --- | --- |
| `RecordingAccessSession` | `[30.0, 50.0)` | `[30000, 50000)` | 21 | `REF` | `V` | 原始基准（含 `M1-REF`、`M2-REF`） |
| `SignalQualityService` | `[30.0, 50.0)` | `[30000, 50000)` | 21 | `REF` | `mixed_quality_metrics` | 列顺序与原始完全一致 |
| `ConnectivityService` | `[30.0, 50.0)` | `[30000, 50000)` | 19 | `REF` | `wpli` | 按契约排除非皮层乳突 `M1/M2` |
| `DirectWelch` | `[30.0, 50.0)` | `[30000, 50000)` | 21 | `REF` | `uV^2/Hz` | 传入全 21 导，列顺序与原始完全一致 |
| `ComparisonService.A` | `[30.0, 50.0)` | `[30000, 50000)` | 19 | `REF` | `uV^2` | 按契约排除 `M1/M2`，含 `sample_range` 证据 |
| `MultiWindow.A` | `[30.0, 50.0)` | `[30000, 50000)` | — | `REF` | `uV^2/Hz` | 返回稳定 `preview_digest` |
| `ResearchBatch.psd` | `[30.0, 50.0)` | `[30000, 50000)` | 19 | `REF` | `uV^2/Hz` | 按契约排除 `M1/M2`，与 `ComparisonService.A` 一致 |

结论：所有入口绝对样本区间均为 `[30000, 50000)`，参考均为 `REF`；21 导与 19 导差异全部为预期的非皮层乳突（`M1-REF`、`M2-REF`）排除规则，**未解释差异为 0**。

### G2 验证结果与回退说明

- 架构、输入、导联身份、对比与质量定向测试：
  - `test_recording_access.py`、`test_analysis_input_validation.py`、`test_eeg_comparisons.py`、`test_backend_responsibilities.py`：40 项通过（修复 5 项既有失败并新增 Phase 2 用例）。
  - `test_wpf_recording.py`、`test_recording_service.py`、`test_source_localization_gate.py`、`test_source_localization_sampling.py`：36 项通过。
  - `test_batch_runs.py -k "quality"`：6 项通过。
  - `test_analysis_montage_snapshots.py`、`test_recording_channel_identities.py`、`test_physiological_channel_identity.py`：49 项通过。
  - `test_algorithm_runtime_architecture.py`、`test_preprocessing_architecture_cleanup.py`：41 项通过。
- `check_file_sizes.py`、`git diff --check`、`openspec validate standardize-backend-responsibilities --strict --no-interactive` 均通过（退出码 0）。
- 无数据库 schema 变更、无算法公式/头模/MRI 变更。如需回退，按本批 7 个源码文件与 3 个测试文件反向撤销即可；不触碰原始录音、人工决定或历史结果。

## G3 阶段验收记录（3.1–3.8）

### 职责拆分与缺陷修复

| 任务 | 修改文件 | 变更摘要 |
| --- | --- | --- |
| 3.2, 3.7 | `backend/app/services/preprocessing/bounded_window_cache.py`（新增）、`offline_scientific_preprocessing.py` | 将 `_LeaderCancelled`、有界 LRU 容量控制、在途请求合并、代次失效、统计与缓存键构造独立迁入 `BoundedWindowCache`；门面文件保持原有公开签名并精简约 135 行。 |
| 3.7 | `backend/app/services/preprocessing/bounded_window_cache.py` | 修复合并等待者在 leader 执行期间阻塞 `future.result()` 无法及时响应取消的问题，改为 50 ms 轮询并调用 `check_cancelled()`，确保单个等待者取消不误杀 leader 或其他等待者。 |
| 3.1–3.6 | `backend/tests/test_scientific_preprocessing_layers.py` | 新增关闭 QC 的有界窗 0 次 `prepare_continuous` 调用断言、合并等待者独立取消测试、以及 10 s 信号重叠拒收 `[1,4)` 与 `[3,5)` 并集后精确 6.0 s 有效时长（`annotate` 0 扣点）验证。 |

### G3 验证结果与说明

- 预处理、缓存、坏道/坏段、ICA 有效性、预览与架构测试：
  - `test_scientific_preprocessing_layers.py`、`test_analysis_preprocess_cache_cancellation.py`、`test_prepared_source_cache.py`、`test_artifact_report_consistency.py`、`test_artifact_removal_validity.py`、`test_offline_bad_channels.py`、`test_artifact_reference_channels.py`、`test_preprocessing_preview_contract.py`、`test_preprocessing_preview_followups.py`、`test_stft_bounded_preprocessing.py`、`test_preprocessing_architecture_cleanup.py`、`test_backend_responsibilities.py`、`test_algorithm_runtime_architecture.py`：**176 项通过**，0 失败。
- 真实录音人工 ICA 决定说明：未伪造或代签任何真实录音 ICA 人工审核记录；缺失/过期/合法/空排除/重建缺口契约均由 `test_artifact_removal_validity.py` 以隔离夹具验证。
- 回退方式：恢复 `offline_scientific_preprocessing.py` 并移除 `bounded_window_cache.py` 及新增测试函数即可；无数据库、公式或资产改动。

## G4 阶段验收记录（4.1–4.10）

### 消除 3 组既存运行时环路与通用运行时算法 ID 分支

| 问题 | 修改文件 | 处理方式与验证 |
| --- | --- | --- |
| 环路 1：`eeg_core.primitives` ↔ `registry` | `backend/app/eeg_core/primitives/registry.py` | 将相对包导入 `from . import ...` 改为显式子模块导入，消除初始化环。 |
| 环路 2：`spectral` ↔ `annotated_spectral` | `backend/app/scientific/primitives/spectral_segment_quality.py`（新增）、`annotated_spectral.py`、`spectral.py` | 原样提取 `_clipping_mask` 与 `_evaluate_segment_quality_batch`（浮点运算顺序零改动），两处均改为依赖共享模块。 |
| 环路 3：`source_forward_inverse` ↔ `source_localization_gate` | `backend/app/scientific/primitives/source_localization_gate.py` | **未修改** `source_forward_inverse.py`（保持 SHA-256 审批指纹不变）；门禁改为通过 `sys.modules.get(...)` 读取已加载求解器版本（默认回退 `APPROVED_SOURCE_ALGORITHM_VERSION`），同时保留单测 monkeypatch 能力。 |
| 全局零环强制检查 | `backend/tests/test_backend_responsibilities.py` | 移除 `pairs` 豁免表，`TopologicalSorter` 在全 `backend/app` 范围内强制 **0 运行时依赖环**。 |
| `algorithm_runtime` 中唯一 `algorithm_id == "rbp"` 分支 | `algorithm_runtime/contracts.py`、`algorithm_runtime/window_evidence.py`、`algorithms/rbp/runner.py`、`services/analysis/runs/run_result_serialization.py`、`tests/test_window_evidence.py`、`tests/test_result_preview_pages.py` | 改为声明式字段 `AlgorithmStructuredSeriesResult.compact_spectral_window_evidence` 与参数 `compact_spectral_evidence`，并在 `test_backend_responsibilities.py` 新增 AST 断言禁止 `algorithm_runtime` 比较内置算法 ID。 |

### 能力矩阵与执行验证

- 官方内置模块（13 项，均经 `builtin_modules.py` 单点注册并与 `authority_manifest.json` 双射）：`psd`、`rbp`、`stft`、`faa`、`iapf`、`brainbeat`、`individualized_brainbeat`、`theta_beta`、`band_ratio`、`peak_frequency`、`cortical_hai`、`fatigue_index`、`meditation_feedback`。
- 研究用例：连接（静态/动态）、CAP、Gaussian-HMM、微状态、Specparam、熵值、PAC、睡眠分期/微结构、模板/个体源定位、地形图、质量中心。
- 实时与回放：6 个 `live_analysis` 适配器与 `playback` WS 会话独立运行，状态与离线缓存隔离。
- G4 批量验证结果（全部 0 失败）：
  - Batch 4A（官方 13 模块、窗口证据、批处理与按需能力，12 个测试文件）：**84 项通过**。
  - Batch 4B（连接、动态连接、CAP、HMM、微状态，5 个测试文件）：**45 项通过**。
  - Batch 4C（Specparam、熵、PAC、睡眠、源定位门禁/核心、地形图，11 个测试文件）：**126 项通过**。
  - Batch 4D（实时契约/协调器、回放、退役拒绝，4 个测试文件）：**47 项通过**。
- `check_file_sizes.py`、`git diff --check`、`openspec validate standardize-backend-responsibilities --strict --no-interactive` 均通过（退出码 0）。
- 回退方式：按本节表格所列文件反向撤销；`source_forward_inverse.py` 与头模/MRI 资产未作任何修改。

## G5 阶段验收记录（5.1–5.12）

### 职责分离与仓储下沉

| 任务 | 修改/新增文件 | 变更摘要 |
| --- | --- | --- |
| 5.1, 5.2 | `models/mri_registration.py`、`services/analysis/mri_registration_store.py`、`services/analysis/mri_registration_service.py`、`api/mri_registration.py`、`scientific/primitives/__init__.py`、`main.py` | 拆分 MRI 配准模型、缓存存储（同盘临时文件原子替换、损坏缓存视为未命中、不可写目录记录脱敏告警不崩溃）与编排服务（按 key 合并并发，不持全局锁求解）；路由仅保留 HTTP 适配与错误映射。 |
| 5.6 | `services/analysis/comparison_errors.py`、`comparison_service.py`、`comparison_multi_service.py`、`api/domain_errors.py`、`api/comparisons.py`、`api/comparisons_multi.py`、`main.py` | 移除服务层对 `fastapi.HTTPException` 的依赖，统一抛出 `ComparisonDomainError` 并由 API 异常处理器映射为原 HTTP 状态码与结构。 |
| 5.8 | `persistence/database.py`、`persistence/repositories/{audit,event_marker,report_snapshot,project}.py`、`services/workspace/{audit,events,reports,projects,research_subjects}.py` | 将 workspace 全部 SQL 与连接迁入仓储层，新增 `PersistenceError` / `PersistenceIntegrityError` 抽象避免 `sqlite3` 泄露至服务层。 |
| 5.9 | `persistence/repositories/{analysis_montage_snapshot,recording_identity_registry,research_batch,batch_run,recording}.py`、`services/recordings/{analysis_montage_snapshots,recording_identity,recording_import,recording_import_errors}.py`、`services/analysis/{comparison_multi_support,comparison_service,research_batch_service,runs/batch_runs}.py` | 将 recordings 与 analysis 全部内嵌 SQL 迁入仓储层；保持单事务 `BEGIN IMMEDIATE` 原子发布与外键约束。 |
| 5.1, 5.12 | `persistence/repositories/algorithm_preset.py`、`services/workspace/algorithm_presets.py`、`api/algorithm_presets.py` | 新增 AST 守卫检出并清除 `api/algorithm_presets.py` 对 `sqlite3` / `persistence` 的直接依赖，改由 `PresetNameConflictError` 映射 409。 |
| 5.1, 5.12 | `backend/tests/test_backend_responsibilities.py` | 新增 `test_services_have_no_http_or_sqlite_imports` 与 `test_api_has_no_locks_sqlite_or_direct_mri_solver`，永久拦截越层回流。 |

### 长方法审查处置（5.3–5.5）

- 已完成职责拆离的服务编排：`mri_registration`（路由/模型/存储/编排分离）、`offline_scientific_preprocessing`（缓存拆至 `BoundedWindowCache`）、`workspace`/`recordings`/`analysis` SQL 仓储分离。
- `microstates_service.analyze`、`specparam_service.analyze`、`compute_specparam_decomposition` 等长函数属于内聚的单次科学求解/响应组装过程；依据 `design.md` D3「不以缩短行数验收」，暂保留以保持浮点运算顺序与局部证据一致性，后续如新增独立子职责再拆分。

### G5 验证结果

- `g5-batch-5a`（架构、MRI、对比、批量、结果契约与预览）：141 项通过；后续修复 `api/algorithm_presets.py` 与 `test_automatic_mri.py` 失败调用计数断言后，复跑 `test_backend_responsibilities.py`、`test_algorithm_presets.py` **17 项通过**，0 失败。
- `g5-batch-5b`（审计、事件、报告、项目、导入、录音服务、导联快照、信号导出）：**81 项通过**，0 失败。
- `check_file_sizes.py`、`git diff --check`、`openspec validate standardize-backend-responsibilities --strict --no-interactive` 均通过（退出码 0）。
- 无 SQLite schema 变更、无科学公式或头模/MRI 资产变更。回退方式：按本节清单反向撤销代码；既有数据库记录与人工审核不受影响。

```powershell
$sets = 'backend_responsibilities algorithm_runtime_architecture current_algorithm_result_contract recording_channel_identities phase2_batch_algorithms batch_stft_engine iapf_posterior_roi batch_runs source_localization_api source_localization_bands band_source_verification waveform_playback artifact_removal_validity artifact_report_consistency iapf_fit_boundaries iapf_diagnostics_contract analysis_montage_snapshots algorithm_result_boundary real_recording_regression'.Split(' ')
$files = $sets | ForEach-Object { "backend/tests/test_$_.py" }
backend\.venv\Scripts\python.exe -m pytest -q @files
dotnet test desktop-client/BrainPlatform.Desktop.Tests/BrainPlatform.Desktop.Tests.csproj -c Release --no-restore --filter "FullyQualifiedName~SignalQualityLifecycleTests|FullyQualifiedName~IapfFitTests|FullyQualifiedName~IapfDetailTests|FullyQualifiedName~SourceLocalization|FullyQualifiedName~WaveformPlayback" --verbosity quiet
Push-Location backend
.\.venv\Scripts\python.exe -m scripts.real_recording_regression compare --recording "$env:EEG_REGRESSION_RECORDING" --baseline "$env:EEG_BASELINE_DIR" --report "$env:EEG_COMPARE_REPORT"
Pop-Location
backend\.venv\Scripts\python.exe -X utf8 backend/scripts/check_file_sizes.py
git -c core.safecrlf=false diff --check
openspec validate standardize-backend-responsibilities --strict --no-interactive
```

G1 仅放行下一批迁移。尚无后端全量、长录音性能、人工 ICA、完整 WPF 实机或冻结包验收结论。不开放门禁，不归档。

## G6 阶段验收记录（6.1–6.8）

### 生命周期、并发、失效代次与断连清理

| 任务 | 修改/新增文件 | 变更摘要 |
| --- | --- | --- |
| 6.1, 6.2 | `backend/app/lifecycle.py`（新增）、`backend/app/main.py`、`backend/app/research_workflow_wiring.py` | 抽离唯一进程资源清单 `AppLifecycle` / `LifecycleStep` / `build_app_lifecycle`；启动失败按逆序回滚已启动步骤并注销监听；`shutdown()` 幂等且单步失败不阻断其余资源回收；`main.py` `lifespan` 改为委托给 `app.state.app_lifecycle`。 |
| 6.2 | `backend/app/services/recordings/recordings.py` | `add_delete_listener` 加锁去重，新增幂等 `remove_delete_listener`，`invalidate_recording` 在锁内快照监听器后于锁外回调，消除并发修改与死锁风险。 |
| 6.2, 6.6 | `backend/app/services/viewer/waveform_playback.py`、`backend/app/api/playback.py` | `WaveformPlaybackSession._run` 改用 `self._stop.wait(...)` 及时响应停止并在置 `running` 前检查 `_stop` 避免竞态；新增幂等 `close()`、`WaveformPlaybackService.close_session()` / `close_all()` 及线程锁保护；WS 断开或异常退出时自动回收会话并关闭 `RecordingAccessSession` 句柄（兼容最小桩服务）。 |
| 6.2–6.7 | `backend/tests/test_app_lifecycle.py`（新增）、`test_waveform_playback.py`、`test_scientific_compute_coordinator.py` | 覆盖启动中断逆序回滚、重复关闭幂等、监听注销、隔离进程内置注册不加载参考实现、MRI 同键合并与异键隔离、有界窗口双等待者取消单方不误杀、`GenerationBoundedResponseCache` 失效/清空后阻断旧代次迟到回写、WS 断连与 `close_all()` 句柄释放、协调器异常释放额度与取消等待、以及同录音连续 3 次打开→分析→退出→重开。 |

### G6 验证结果

- 定向套件（`test_scientific_compute_coordinator.py`、`test_generation_bounded_cache.py`、`test_run_queue.py`、`test_waveform_playback.py`、`test_live_analysis_coordinator.py`、`test_analysis_preprocess_cache_cancellation.py`、`test_app_lifecycle.py`、`test_automatic_mri.py`、`test_backend_responsibilities.py`、`test_algorithm_runtime_architecture.py`、`test_preprocessing_architecture_cleanup.py`）：修复 1 处回放启动竞态与测试夹具参数后复跑，**146/146 通过**，0 失败。
- `test_app_lifecycle.py` + `test_backend_responsibilities.py` 终验：**30/30 通过**，0 失败。
- 回退方式：撤销 `lifecycle.py`、`recordings.py`、`waveform_playback.py`、`api/playback.py`、`research_workflow_wiring.py`、`main.py` 及对应测试改动即可；无 schema、公式或资产变动。

## G7 集中整改复核（2026-12-27）

以上 G1–G6 为当时记录。本节覆盖最终候选、此前遗漏和仍未放行的项目。复核保留了原始对照结果，包括非零退出。未修改原录音、人工决定、科学公式、头模或 MRI 资产。

### 7.1 生产清单与 G5、G6 补充

- G1 为 `ae1011ee` 加最初的在途修改。最终 `backend/app` 的 536 个 Python 文件以 G1 路径排序口径计算，摘要为 `b99cc389230c7e46441b5f4d350e66abe03565883f4c79b393547bb5a0fa6f10`。128 个 HTTP 路径、145 项操作、1 条回放 WS。最终冻结包的 536 个模块与源码递归比较字节码、名字、局部变量和常量，无缺失或差异。
- [职责表与 110 个长方法的处置](../../../docs/architecture/backend-module-boundaries.md) 已同步。生产目录无未归属项，静态守卫未检出违规依赖、环、通用运行时按算法 ID 分支或重复权威。13 项注册与科学权威双射。覆盖嵌入 SQL、仓储、装配、模型调用科学内部实现等反例。全窗发布及动态缓存的事务归仓储层，窗口状态与跨层默认值归纯契约。
- 5.2–5.6 由应用服务负责校验、调用和响应。MRI 缓存拒绝损坏、非有限及不符合求解器约束的仿射，同键取消按消费者计数。多窗对比拆分资格、对齐、执行、汇总与发布前复检，单侧有效时不再访问未初始化变量。质量桥接证据统一应用有效掩码。HMM、动态连接及源定位的独立响应构造保留算法专属字段。
- 微状态、谱参数、PAC、熵复用输入准备、证据或取消保护下的发布，四个服务文件由 397/368/327/316 行变为 391/350/305/293 行。专项统计和求解顺序仍在各自模块。不同科学键独立，已支持共享的计算按消费者管理，普通结果缓存只保证代次隔离，不能据此推断所有 HTTP 请求都仅计算一次。
- 6.2–6.8 覆盖启动中断、监听移除、资源逆序释放、重复关闭、缓存超时、等待者取消、失效与发布、运行中停止及写出竞争。停止时先持久化取消状态，再清理未发布工件。动态窗、实时任务和持久队列由各自所有者收回。由 WPF 启动的后端通过私有管道停止，不设置远程停机接口。

### 7.2 同源核对与例外

[逐场景索引](verification-cases.csv) 共 385 个唯一场景，REF 140、AVG 140、在线 M1 105。仅使用授权 WPF-A，1000 Hz，绝对原始样本左闭右开。M1 通过临时导联快照指定负端，未修改原配置或模拟硬件采集。表中 completed 为 Run 状态，valid 为响应质量，均不能解释为每个内部子窗均有效。参数列为规范化配置或 HTTP 选项摘要前 12 位，非个人审核文件摘要。

|组|场景|核对范围|结论|
|---|---:|---|---|
|A|36|9 个官方算法，REF/AVG，静态及动态，预处理选项关闭|原基线对照，16 行修正证据|
|B|120|另 4 个算法关闭，全部 13 个算法 annotate/reject，两种参考及执行方式|原基线对照，80 行修正证据|
|D|78|13 个算法，M1，三种坏段策略及两种执行方式|原基线对照，48 行修正证据|
|E|52|13 个算法，REF/AVG，原人工确认 ICA 与 reject，静态及动态|36 行有旧版结果，16 行旧版拒绝，按下文独立核查。共 32 行修正证据|
|C/F/G|54/27/18|9 个研究 HTTP 入口，三种参考与三种坏段策略，另含 REF/AVG 已审核 ICA|98 次返回 200，F020 两版均按约拒绝，详见末尾复核|

- 科学验证的本地记录位于隔离目录 `.artifacts/backend-remediation-1798286696171/`，仅索引和本报告可提交。A/B/D/E 对应 `review-<组>.json` 和 `review-<组>-rows.json`，C/F/G 的 proof 列对应两版日志前缀。旧版生产文件从已核对的 G1 副本加载。研究接口复用同一计算版本，后续修正限官方角色输入与 Run 证据，不参与这些 HTTP 调用。
- 官方入口调用 `scenario_config` 和 `snapshot_run`，取 [0,30) s。关闭指未附加可选预处理，算法自带滤波仍生效。额外四项选择 Fz、Pz、O1、O2，HAI 30 s 步长 5 s，其他三项 4 s 步长 1 s。有效窗口和整次运行区间分别登记。G1 容差见上文，未变字段、数组及质量标志一并核对，数组最大绝对差 0，无最大偏差位置。
- 审核回放同时核对人工决定、确认时间、逐成分选择、FIF 文件摘要、原始通道身份侧车和导联快照。隔离库遗漏侧车时正确拒绝应用。补齐后发现另一个独立问题，四项算法在审核的 21 个真实通道之外增加了虚拟 Oz，改变拟合掩码。现在应用已审核 ICA 后才按原公式由 O1/O2 生成虚拟 Oz，保留缺口和两个质量来源。无 ICA 及物理 Oz 的路径不变。原版拒绝的 16 行标为 `review-E/repeat`，两次候选运行一致，另用已知波形、倒序通道、缺失和移除来源测试验证，不能宣称与原版数值等价。未产生或更改任何审核决定。
- 证据修正与算法结果分别验收。保留 `channel` 的显示用途，`effective_channels` 读取实际顺序。原采样率取样本坐标，缺少专项采样率时按原时钟填充。保留原始 `review-compare.json` 非零退出，115 项身份差异全部位于生产文件清单，72 处字段级差异均为通道、采样率或相应输入摘要。独立参考 6,506,918 项无失败，最大绝对差 2.49e-13，源文件前后 SHA-256 一致。
- `verified-delta-summary.json` 单独复核 286 行。为每次 Run 从原始证据重算规范化 SHA-256，检查顶层和内层摘要一致、通道与原映射逐列一致、两个采样率与原采样坐标一致。176 行有预期调整。第一轮核对只处理了内层摘要，仍报告 16/80/48/32 处顶层摘要变化。复核逐项检查这些路径，排除已验证的五类字段（通道列表、顶层采样率、原始和有效采样率、两处摘要）后其余快照完全一致。未覆盖基线、修改严格脚本或放宽数值容差。
- HTTP 入口为静态连接 10 s、动态连接 60 s（10 s 窗、2 s 步长、3 类）、CAP/HMM 60 s、微状态/谱参数/熵/PAC 30 s、质量 20 s。PAC 仅相位 6 Hz、幅度 30 Hz、置换 0 次。早期动态连接 5 s 参数两版均拒绝，未计为成功。排除分配 ID、计时、缓存命中、实现版本、导出文本及其摘要后，比较了 1,137,255 个数值字段（98 个成功响应）和响应结构，最大差 0。未声称这些接口的导出字节一致。

### 7.3 压力与回退

- `stress.json` 为 3 小时合成信号，250 Hz、8 导、4 并发、540 个 20 s 窗，2 s 上下文，1–50 Hz 和 50 Hz 陷波。同一依赖，基线与候选冷读 3.941/3.188 ms、热读 0.1055/0.0257 ms、窗口耗时中位数 21.812/21.623 ms、预取消 0.0097/0.0095 ms。各 540 次读取，单次至多 6000 点，11 次命中，保留 8 项。Python 跟踪峰值 11,964,962/11,816,338 字节，并发输出摘要一致。只覆盖有界准备路径，未量测全进程 RSS 或所有算法吞吐。
- 隔离目录先装候选，再切回 G1 的 526 文件副本。回退后严格比较退出 0，见 `verified-after-rollback.json`。该演练在最后证据字段更正前进行。正式回退应停止自有后端，保留原始录音、审核记录、数据库和工作区改动，在新目录恢复匹配的 G1 代码与依赖，仅隔离不兼容的派生缓存，然后按任务表执行 compare，复查旧记录、制品索引与重开。没有数据库迁移。

### 7.4–7.6 回归、退出和未验收范围

- 后端全量初跑发现停止期间的未发布工件清理竞态，调整终态保存顺序后复跑 2434 通过、2 跳过（Windows 符号链接权限、固定 NumPy/SciPy 的 Welch 摘要条件），见 `final/suite.log`。后续变更以受影响套件复跑，最终 326 通过、1 跳过，见 `last-tests.log`。两个计数不可相加，末次变更后未重复全量。
- Windows x64 独立 PyInstaller 目录，沿用发布依赖与授权资源，未带未批准的源模型。运行时设置离线标志及不可达的 HTTP(S) 代理，仅放行回环代理例外，未禁用宿主网卡。检查 ICLabel、ONNX、睡眠模型等依赖与健康接口。冻结警告涉及可选模块，未将启动成功外推为全部模型可运行。
- 仅关闭管道时有一次等待 20 s 超时，独立复测三轮正常，不能断言原超时的唯一原因。WPF 改为写停止字节后关闭。模拟另一个写端持续打开，同一隔离库连续启动、读取、计算、关闭 6 次，退出码均为 0，耗时 0.77–1.32 s。第 2 次在计算中停止，下次读回 cancelled。保留 10 s 后仅对自有进程树执行的强制回收。没有修改外部服务的生命周期。
- WPF Release 一次出现旧布局恢复 beta 用例失败，独立复跑 5 轮及后续全量均通过，未能稳定重现。最终配好真实 HTTP 导出条件后全量 2168/2168 通过。独立读取两份临时导出，EDF/BDF 均为 28 导、1000 Hz、149.982 s，临时导出已释放。证据见 `evidence/wpf-accept.log` 与 `evidence/owner.log`。
- **7.2 保留未完成**。385 个场景中 368 个可与旧版比较数值，1 个可比对拒收行为，16 个仅可验证恢复计算和复现性。M1 没有适配该快照的人工 ICA 决定。授权 WPF-A 的导出测试不等于在原生 EDF/BDF 上跑完全矩阵。源定位发布包未获模型分发授权，睡眠分期、实时硬件、所有 A/B、联动和批量组合未做同等规模的真实回放。没有人工 WPF/WebView2 目视或宿主整机断网验收。不得把本报告用于宣布全域验收、归档或对外发布。
- 复核命令见 [任务表](tasks.md)。文件规模、差异和本变更 OpenSpec 严格校验通过。

### 集中整改后的全量测试复核（2026-12-27）

本节为当前工作区的复跑结果，优先于上面的中途回归计数。私有日志目录为 `.artifacts/full-test-1798307168785/`。未改动生产代码、测试断言、冻结快照、用户录音或 ICA 决定。

- 后端 `python -m pytest -v -rs --tb=short backend/tests` 共 2442 项，2427 通过，13 失败，2 跳过，耗时 564.79 s。13 项均在 `test_result_boundary_baseline.py` 的 `analysis_provenance.sfreq_hz` 上失败，冻结值为空，当前值和样本坐标均为 200 Hz。涉及 band_ratio、brainbeat、iapf、peak_frequency、psd、rbp、stft、theta_beta。单独复核时隔离该字段，其他快照与数组在原容差内一致，时间轴严格相等。保留原测试失败，需核对兼容性要求后再处理。见 `backend.xml` 和 `tolerance.log`。
- 跳过的 Welch 摘要在独立 Python 3.10、NumPy 2.2.6、SciPy 1.15.3 环境下补跑，参考文件 3 项通过。Windows 文件符号链接权限不足，缓存路径防护测试未执行。主环境另有 YASA 载入不同版本 scikit-learn LabelEncoder 的警告，接口测试通过不能证明跨版本输出等价。
- WPF Release 2168/2168 通过，含本地冻结后端真实 HTTP 导出。独立 EDF、BDF 读取均为 28 导、1000 Hz、149.982 s。Node 30/30 通过。两个回溯启动探针退出码均为 0。独立合成采集宿主选择 ui-custom 后两次尝试进入采集，均停在 Ready，界面提示先选择项目；Verify-Evidence 报缺少 Previewing。未完成采集、暂停、恢复与停止验证，不能外推至真实硬件。
- 更正 F001–F027。旧验证按照第一个非默认导联选取，在已有 AVG 和 M1 的库中误选了 AVG。复核改用隔离库，唯一匹配 M1 导联输出，并核查成功响应的实际通道。A/B/D/E 共 286 行与上次候选证据和数组核对相同。C/G 共 72 行比对通过。F 组对 G1 和当前版本独立回放，26 行有数值，F020 的 [0,10) s 与拒收段相交，两版均返回 409 和 `REJECTED_ARTIFACT_INTERVAL`，不填有效区间、通道或误差。额外从 10 s 至 70 s 连续 6 个 10 s 窗均成功且两版一致，未替换原拒收行。日志见 `matrix-*.log`、`verified-M1-*.log` 和 `extra-M1-*.log`，旧 researchonline 证据作废。
- 回放架构、源模型完整性、文件规模、Git 差异与本变更严格校验通过。全库 OpenSpec 普通模式 157/158 通过，`fix-iapf-default-contract-consistency` 漏掉主规范既有的默认 5 秒步长场景，拟改为 2 秒的设计需明确处理该场景。全库严格模式 85/158 通过，另有 72 份主规范因占位说明或过长要求未通过。详见 `spec_json.log`。

## 修复后全量复验

以下结果更新上节中的失败记录。原始冻结文件、数组容差、科学算法及生产采样率字段均保留。

- 后端全量 2,442 项，2,440 通过，0 失败，2 跳过，874 条警告，用时 728.89 秒。冻结边界 60/60 通过。此前失败的 13 项来自旧快照顶层采样率为空。仅在旧快照保存了采样坐标时，先核对冻结输入与坐标采样率相等且为正，再要求当前原始、有效和顶层采样率均匹配，其他字段仍按原规则比较。
- Welch 参考摘要在独立 Python 3.10、NumPy 2.2.6、SciPy 1.15.3 环境补跑，参考套件 3/3 通过。当前 Windows 账户无法创建符号链接，链接缓存文件拒绝用例仍未执行。
- 桌面 Release 2,168/2,168 通过。冻结后端通过 HTTP 导出真实录音后，分别读回 EDF、BDF，均为 28 导、1,000 Hz、149.982 秒。回溯启动及启动中关闭两个探针退出码均为 0。
- 合成采集宿主先初始化测试项目，再加载受试者控件。预览和写入录音共用导联存储。预览、记录、暂停、恢复、停止五阶段通过 Verify-Evidence 检查。落盘 364 批，共 18,200 个样本，有效时长 18.2 秒，暂停间隔 3,350 个样本，CH3 和 CH5 分别保留 F88 和 F3。此项仅覆盖合成设备。
- 3D 显示与 MRI 的 Node 测试 30/30 通过。回放架构和文件规模检查通过。全库 OpenSpec 严格校验 158/158 通过，含 61 个变更及 97 份规范。IAPF 默认仍为 30 秒窗、5 秒步长，保留显式旧参数。
- 本轮未扩大 7.2 的同源数据覆盖。原矩阵仍为 384 项通过、1 项预期拒收。真实人工 ICA、更多原生录音和受限入口仍需独立证据，保留未勾选状态。
