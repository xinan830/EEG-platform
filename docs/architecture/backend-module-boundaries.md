# 后端模块边界与职责规范

更新于 2026-12-26。路径相对仓库根目录。本文档与 [工程开发契约](../工程开发契约.md)、[科学后端实现归属](scientific-backend-ownership.md)、[代码规模策略](../code-size-policy.json)、[排障与恢复手册](../operations/troubleshooting-and-recovery.md) 及 [权威清单](../../backend/app/scientific/authority_manifest.json) 保持一致，并由 [test_backend_responsibilities.py](../../backend/tests/test_backend_responsibilities.py)、[test_algorithm_runtime_architecture.py](../../backend/tests/test_algorithm_runtime_architecture.py) 与 [check_architecture_governance.py](../../backend/scripts/check_architecture_governance.py) 自动化强制检查。

## 1. 生产模块职责归属表

`backend/app/` 下所有生产文件与目录均有唯一归属，无未登记模块、无临时豁免、无运行时导入环：

| 责任域 / 入口 | 唯一职责 | 允许依赖的内部域 | 禁止事项 |
| --- | --- | --- | --- |
| `server_entry.py`、`main.py`、`research_workflow_wiring.py`、`lifecycle.py` | 进程启动、依赖装配、路由挂载、资源生命周期与注销 | 所有生产域 | 科学公式、业务 SQL、被下层模块导入 |
| `bootstrap/`（含 [builtin_registry.py](../../backend/app/bootstrap/builtin_registry.py)） | 官方内置算法的唯一注册点 | `algorithm_runtime`、`algorithms` | 业务编排、加载验证专用参考实现 |
| `api/` | HTTP/WS 协议适配、请求上下文、断连处理与领域错误映射 | `models`、`services`、`core`、公开异常 | 直读 EEG、业务锁 (`Lock`/`RLock`)、直接调用 MRI/科学求解器、SQL/`sqlite3` |
| `models/` | 传输与持久化 DTO、字段约束、纯契约转换 | `algorithm_runtime`、`scientific/contracts`、`core` | 导入 `services`、`api`、`persistence` 或执行算法 |
| `services/` | 业务用例编排、事务范围、缓存与计算调度 | 按下表子域白名单；公开科学接口、`algorithm_runtime`、`persistence` | 复制科学公式、直接导入 `fastapi`/`starlette`/`sqlite3`/组合根 |
| `algorithm_runtime/` | 通用注册契约、版本解析、窗口规划、输入/输出/证据校验 | `scientific`、`core` | 导入具体算法包、按 `algorithm_id` 分流、拥有业务队列 |
| `algorithms/<id>/` | 官方算法 manifest、参数、公式、质量判据与专属证据 | `algorithm_runtime`、`scientific`、`core` | 导入 `services`/`api`/`persistence`，自行规划窗口或缓存复用 |
| `scientific/contracts`、`primitives`、`quality` | 共享科学契约、纯计算原语与质量判据（经门面导出） | `core`（仅限基础纯工具） | 依赖 `services`、`api`、`persistence`、显示或具体注册 |
| `persistence/` | SQLite 连接、迁移、事务与仓储（SQL 唯一拥有者） | `models`、`core` | 业务决策、调度、服务回调、科学公式 |
| `definitions/`、`eeg_core/` | 元数据/拓扑校验与闭集类型词汇 | `eeg_core`、`scientific` | 恢复执行图、充当新公式入口 |
| `core/` | 配置、校时、日志、动态窗身份与合法状态转换等纯契约 | 无业务上层依赖 | 吸收算法策略或领域版本猜测 |
| `assets/` | 只读资产、摘要校验与许可声明 | 无 | 运行时改写资产 |

## 2. `services/` 子域直接依赖白名单

子域间必须单向无环（表中省略 `services.` 前缀）：

| 所有者 | 责任 | 允许依赖的其他服务子域 |
| --- | --- | --- |
| `workspace` | 项目、受试者、会话、事件、报告、预设、审计用例 | 无 |
| `recordings` | 导入、源身份、访问会话、原始通道、导联快照、角色、几何 | `workspace` |
| `viewer` | 波形预览、因果显示滤波、检查点、回放会话、显示导出 | `recordings` |
| `preprocessing` | 离线预处理门面、坏道/坏段、ICA、准备信号与有界窗口缓存 | `recordings` |
| `analysis` | 研究用例、输入适配、对比、MRI 配准编排、计算协调、响应 | `preprocessing`、`recordings`、`workspace` |
| `analysis.windows` | 动态窗状态、按需工作者、窗口制品、复用与恢复 | `analysis`、`recordings`、`workspace` |
| `analysis.runs` | Run、批量、持久队列、执行与发布 | `analysis`、`analysis.windows`、`preprocessing`、`recordings`、`workspace` |
| `analysis.results` | 当前结果读取与投影、分页、地形图与来源证据 | `analysis.runs`、`recordings`、`workspace` |
| `live_analysis` | 实时会话、增量状态、实时科学适配 | `analysis.results`、`recordings` |

## 3. 资源生命周期与唯一所有者

进程级资源统一在 [lifecycle.py](../../backend/app/lifecycle.py) 的 `AppLifecycle` 中登记，启动中途失败按逆序回滚，关闭操作幂等且自动注销监听：

| 资源 | 所有者 | 作用域 | 启动 / 关闭契约 |
| --- | --- | --- | --- |
| `persistent_run_worker` | `run_worker` | 进程 | `start()` 启动交互/批量双通道工作者；`stop()` 停止接单并回收线程 |
| `waveform_playback_service` | `waveform_playback_service` | 进程 / WS 会话 | WS 断开调用 `close_session()`；进程退出调用 `close_all()` 停止线程并释放访问句柄 |
| `dynamic_window_service` | `dynamic_window_service` | 进程 | `close(wait=True)` 停止接单并等待恢复线程及工作者 |
| `scientific_compute_coordinator` | `scientific_compute_coordinator` | 进程 | `close()` 置关闭态并唤醒等待者 |
| `live_analysis_coordinator` | `live_analysis_coordinator` | 进程 / 实时会话 | `shutdown(wait=True)` 终止活动会话并关闭线程池 |
| `live_faa_periods` | `faa_period_service` | 进程 / 实时会话 | `shutdown(wait=True)` 清理采集周期并关闭线程池 |
| `live_recording_access` | `live_recording_access_service` | 进程 / 实时会话 | `close_all()` 关闭所有实时读取缓冲 |
| `live_filter_service` | `live_filter_service` | 进程 / 实时会话 | `close_all()` 清理全部实时显示滤波状态 |
| `research_batch_service` | `research_batch_service` | 进程 / 批量任务 | `shutdown(wait=True)` 取消活动批处理工作者 |
| `spikenet2_ied_service` | `spikenet2_ied_service` | 进程 / 磁盘缓存 | `shutdown(wait=True)` 释放 ONNX 运行时并注销删除监听 |
| 删除录音监听 | `recording_service` | 进程 | `add_delete_listener()` 去重加锁；`shutdown()` 调用 `remove_delete_listener()` 注销（含波形、SpikeNet2 与全部分析缓存服务） |
| 项目回收站 (`project_trash`) | `ProjectTrashRepository` | SQLite / 会话 | 软删置 `trashed_at`；恢复清空；彻底删除联动 `_delete_recording` 触发全量删除监听 |
| vEpiSet MAT 导入 (`vepiset_mat`) | `services/recordings/vepiset_mat.py` | 临时工作副本 | 服务层拥有 `TemporaryDirectory`、512 MiB 流式校验与 `VepisetImportError`；API 层仅做协议适配与 `request_id` 记录 |
| 派生缓存与 MRI 配准存储 | 各服务及 `MriRegistrationStore` | 录音 / 键 | 通过代次（generation epoch）阻断旧请求迟到回写；同盘临时文件原子替换 |
| SQLite 连接与事务 | `persistence/repositories/*` | 用例事务 | 仓储唯一拥有 SQL，异常整体回滚，`PersistenceError` 抽象隔离 `sqlite3` |

离线角色信号由 `analysis/electrode_signal_source.py` 负责。应用已审查 ICA 时，保持审核的真实输入顺序与有效掩码，清洗后再从同参考 O1、O2 合成缺失的 Oz。保留两个来源用于质量判定，不得向审核输入追加虚拟电极。物理 Oz 优先。未使用 ICA 的处理顺序不变。

`analysis.results` 输出的 `channel` 是显示标签。`effective_channels` 优先取结构化通道顺序或持久化通道映射，不解析显示标签。原采样率使用样本坐标，求解采样率使用专项证据，缺失时沿用原时钟。修正证据时同步更新输入摘要，禁止改写历史制品。

桌面端仅对自己启动的 Windows 后端设置 `BRAIN_OWNER_STDIN=1` 和重定向输入管道。正常退出先写入停止字节再关闭写端。即使另一个进程保留了写端，服务循环也能观察到停止字节。父进程意外退出时，最后一个写端关闭同样触发 lifespan 清理。桌面端等待 10 秒，超时才对已持有的进程树执行强制回收。独立运行的后端不依赖 stdin。

启动失败时逆序释放已经装配的资源，由启动方负责清理未完整启动的线程。队列停止取任务，运行中任务在协作检查点取消，终态持久化后才能移除未发布文件。MRI 配准每个消费者单独取消，最后一人离开后禁止提交映射。

动态窗口状态共享 `core/dynamic_window.py`。批次认领、发布与维护清理事务分别在 `persistence/repositories/full_window_batch_publish.py` 和 `dynamic_cache.py`。服务侧保留执行、并发准入和文件处理。协议默认值放在 `scientific/contracts/analysis_defaults.py`，DTO 不导入科学实现。

## 4. 新增模块接入步骤

### 4.1 新增官方算法

1. 在 `backend/app/algorithms/<id>/` 实现 `manifest.py`、配置、公式、质量判据、`runner.py`（仅依赖 `algorithm_runtime`、`scientific`、`core`，禁止导入 `services`）。
2. 在 [builtin_modules.py](../../backend/app/algorithms/builtin_modules.py) 注册该模块。
3. 在 [authority_manifest.json](../../backend/app/scientific/authority_manifest.json) 登记唯一权威项，确保 `capability`、`scientific_version` 与 `implementation_identity` 双射一致。
4. 如需新的通用运行时行为，在 `algorithm_runtime` 增加声明式契约字段，**禁止**写 `algorithm_id == "<id>"` 分支。
5. 运行 `backend\.venv\Scripts\python.exe -m pytest -q backend/tests/test_backend_responsibilities.py backend/tests/test_algorithm_runtime_architecture.py` 验证通过。

### 4.2 新增研究服务

1. 按职责放入 `backend/app/services/<subpackage>/`，仅调用白名单内的其他服务子域、公开科学门面（`app.scientific.primitives` / `app.scientific.quality`）和仓储层。
2. 定义领域异常（如需要 HTTP 状态码差异），在 `backend/app/api/domain_errors.py` 与 `main.py` 映射，禁止在服务中导入 `fastapi`/`starlette`。
3. 如持有缓存，实现 `invalidate_recording(recording_id)` 和 `clear_caches()`，并加入 `research_workflow_wiring.py` 的 `analysis_cache_services()` 与 `lifecycle.py` 监听注销清单。
4. 在 `backend/app/api/` 新增薄路由层，仅做 DTO 校验、调用服务与错误映射。

### 4.3 新增 SQLite 仓储

1. 在 `backend/app/persistence/repositories/` 新增仓储类，使用 `connect_database` 并封装 `sqlite3.Error` 为 `PersistenceError` / `PersistenceIntegrityError`。
2. 在 `backend/app/persistence/repositories/__init__.py` 导出仓储。
3. 服务层通过仓储调用数据读写并界定原子事务范围，禁止在 `services/` 或 `api/` 中出现嵌入式 SQL。

## 5. 长方法逐项评估

以下以本次验收候选的 `backend/app` 为根。行数按 AST 函数定义到结束行计，含嵌套函数。每行记录当前保留边界或已拆职责。存在新变更原因时应复评，文件级规模规则仍由工程契约负责。

| 文件、起始行与函数 | 行数 | 处置依据 |
| --- | ---: | --- |
| `algorithm_runtime/group_execution.py#L77` · `_validate_and_order` | 106 | 在一次排序中验证整组输出对齐和标识 |
| `algorithm_runtime/result_validation.py#L20` · `validate_algorithm_result` | 134 | 结果契约逐字段校验共享同一 manifest |
| `algorithms/brainbeat/compute.py#L11` · `compute_brainbeat` | 125 | 单一 BrainBeat 特征与证据保持相同运算顺序 |
| `algorithms/brainbeat/runner.py#L106` · `execute_dynamic` | 111 | 动态帧与证据共同按原始样本顺序发布 |
| `algorithms/brainbeat/window.py#L48` · `execute_window` | 92 | 单窗输入、有效性与返回数组同一窗口 |
| `algorithms/faa/window.py#L45` · `execute_window` | 98 | 单窗输入、有效性与返回数组同一窗口 |
| `algorithms/iapf/official.py#L142` · `estimate_iapf` | 182 | 保留峰频候选与质量判定顺序 |
| `algorithms/iapf/runner.py#L114` · `execute_dynamic` | 139 | 保留动态有效掩码及状态推进顺序 |
| `algorithms/psd/batch_runner.py#L20` · `execute_psd_dynamic_batch` | 206 | 批处理分块与频率轴共用缓冲，保持内存界限 |
| `algorithms/psd/runner.py#L327` · `execute_dynamic` | 139 | 保留动态有效掩码及顺序 |
| `algorithms/rbp/frame.py#L40` · `execute_rbp_frame` | 172 | 单帧功率与质量分母使用同一有效集合 |
| `algorithms/rbp/runner.py#L145` · `_execute_dynamic_batch` | 124 | 批次迭代保持帧索引与结果一一对应 |
| `algorithms/stft/batch.py#L37` · `_process_stft_batch` | 181 | STFT 批次共用频率轴和分块结果 |
| `algorithms/stft/runner.py#L217` · `_execute_dynamic_batch` | 85 | 保留批次取消检查与输出顺序 |
| `algorithms/theta_beta/runner.py#L113` · `execute_dynamic` | 141 | 逐帧状态与有效性一并推进 |
| `core/effective_evidence.py#L24` · `build_effective_evidence_v1` | 87 | 单一有效证据契约字段映射 |
| `persistence/repositories/dynamic_attempt.py#L57` · `create_attempt` | 89 | 事务内完成占用、容量检查与登记 |
| `scientific/artifact_removal.py#L251` · `fit_ica_model` | 121 | ICA 拟合确定性和输入矩阵秩检查共同维护 |
| `scientific/artifact_segments.py#L245` · `detect_artifact_segments` | 118 | 保持坏段合并和全局时间坐标 |
| `scientific/bad_channels.py#L178` · `detect_bad_channels` | 127 | 保留坏道各判据与通道顺序 |
| `scientific/electrodes/roles.py#L115` · `resolve_posterior_roi` | 110 | 固定后部 ROI 选择优先级和来源 |
| `scientific/ica_classifier.py#L299` · `classify_ica_components` | 83 | 分类特征与成分索引一一对应 |
| `scientific/primitives/annotated_spectral.py#L66` · `estimate_annotated_channel_psd` | 228 | 保持分段拒收与 Welch 分母一致 |
| `scientific/primitives/batch_spectral.py#L112` · `_evaluate_window_chunk` | 209 | 共享批次 FFT 临时数组 |
| `scientific/primitives/batch_strict_spectral.py#L101` · `_evaluate_strict_chunk` | 113 | 严格分段与窗口索引共用一个分块 |
| `scientific/primitives/connectivity.py#L91` · `compute_functional_connectivity` | 173 | 连接矩阵和有效 epoch 保持一致 |
| `scientific/primitives/dynamic_connectivity_clustering.py#L69` · `cluster_connectivity_states` | 187 | 聚类初始化、收敛与标签排序保持复现 |
| `scientific/primitives/dynamic_connectivity_windows.py#L127` · `extract_windowed_connectivity` | 82 | 统一网格与缺失窗索引 |
| `scientific/primitives/entropy_map.py#L136` · `compute_entropy_complexity_map` | 108 | 两个熵指标保持共享有效分段 |
| `scientific/primitives/entropy_map.py#L246` · `build_entropy_topomap` | 104 | 地形映射与缺失区域共同生成 |
| `scientific/primitives/envelope_cap_clustering.py#L72` · `cluster_envelope_cap` | 196 | 保持包络聚类与随机初始化顺序 |
| `scientific/primitives/envelope_features.py#L131` · `extract_band_envelope_bins` | 128 | 包络分箱和连续片段边界保持一致 |
| `scientific/primitives/gaussian_hmm.py#L25` · `fit_gaussian_hmm` | 230 | 保留 HMM 序列边界、重启与评分顺序 |
| `scientific/primitives/microstates.py#L103` · `compute_microstates` | 258 | 保留 GFP 分段、聚类及反向拟合顺序 |
| `scientific/primitives/pac.py#L102` · `compute_pac_comodulogram` | 231 | 随机置换与多重比较保持同一检验族 |
| `scientific/primitives/signal_quality.py#L79` · `evaluate_channel_quality` | 207 | 保留通道全窗与逐窗质量统一口径 |
| `scientific/primitives/sleep_staging.py#L288` · `run_yasa_sleep_staging` | 104 | YASA 类别和原始分期时钟一致 |
| `scientific/primitives/source_forward_inverse.py#L260` · `_solve_template_sloreta_unchecked` | 141 | 受审核的正逆解内核保持原样 |
| `scientific/primitives/source_geometry.py#L56` · `validate_source_model_geometry` | 137 | 源点、坐标系和几何顺序必须一起核对 |
| `scientific/primitives/source_localization_gate.py#L226` · `_inspect_offline_source_model_assets` | 185 | 逐项校验版本、摘要与许可门禁 |
| `scientific/primitives/source_model_bundle_check.py#L40` · `verify_bundle_structure_and_assets` | 96 | 资产清单逐项核对几何与摘要 |
| `scientific/primitives/specparam_decompose.py#L149` · `compute_specparam_decomposition` | 270 | 同一谱拟合过程共用频率网格与候选峰 |
| `scientific/primitives/specparam_peak_validation.py#L255` · `validate_candidate_peak` | 87 | 单峰验证与区间证据共用分块结果 |
| `scientific/primitives/specparam_quality.py#L58` · `assess_four_tier_channel_quality` | 99 | 四级质量判据优先顺序固定 |
| `scientific/primitives/specparam_topomap.py#L81` · `build_exponent_topomap` | 118 | 空间覆盖掩码与插值输出同源 |
| `services/analysis/batch_spectral_source.py#L213` · `iter_batch_annotated_spectra` | 178 | 流式读取与缓存租约共同限定分块生存期 |
| `services/analysis/batch_spectral_source.py#L70` · `build_window_evidence` | 141 | 证据直接引用批次实际覆盖范围 |
| `services/analysis/batch_strict_spectral_source.py#L203` · `iter_batch_strict_spectra` | 188 | 严格分块读取与缓存租约共同管理 |
| `services/analysis/batch_strict_spectral_source.py#L76` · `build_window_estimate` | 125 | 估计结果与窗口证据一次生成 |
| `services/analysis/comparison_export.py#L29` · `build_comparison_exports` | 81 | 同一冻结结果生成两种导出格式 |
| `services/analysis/comparison_service.py#L84` · `_evaluate` | 87 | 单次比较统一预检与计算条件 |
| `services/analysis/connectivity_service.py#L47` · `compute_window` | 166 | 保留专项连接编排，数值求解由科学层执行 |
| `services/analysis/dynamic_connectivity_response.py#L25` · `build_dynamic_connectivity_response` | 198 | 响应映射已独立，状态行与原窗口一一对应 |
| `services/analysis/dynamic_connectivity_service.py#L106` · `compute_states` | 210 | 保留输入、窗口资格和聚类调用顺序，响应已独立 |
| `services/analysis/entropy_service.py#L101` · `analyze` | 193 | 已抽通道资格、输入标识和发布，保留双指标证据组装 |
| `services/analysis/envelope_cap_response.py#L27` · `build_envelope_cap_response` | 197 | 响应映射已独立，保留帧选择与空间状态对应 |
| `services/analysis/gaussian_hmm_response.py#L29` · `build_gaussian_hmm_response` | 226 | 响应映射已独立，保留后验概率与原序列顺序 |
| `services/analysis/microstates_reference.py#L105` · `resolve_configured_microstates_reference` | 92 | 参考规则来自同一导联配置 |
| `services/analysis/microstates_service.py#L111` · `analyze` | 281 | 已抽角色与发布，保留专属重参考和 GFP 证据 |
| `services/analysis/montage_formula_validation.py#L165` · `resolve_ordered_template_channels` | 82 | 共享模板顺序与资格错误判定 |
| `services/analysis/pac_service.py#L85` · `_analyze` | 221 | 已抽通道资格、输入标识和发布，保留置换证据 |
| `services/analysis/posterior_roi_source.py#L49` · `load_posterior_roi_spectrum` | 160 | ROI 加权与频谱返回共用频率轴 |
| `services/analysis/quality_export.py#L22` · `build_quality_exports` | 101 | 导出独立，CSV 与 JSON 来自相同评估快照 |
| `services/analysis/results/analysis_provenance.py#L90` · `build_analysis_provenance` | 106 | 单一运行来源映射 |
| `services/analysis/results/result_scalar_inputs.py#L146` · `build_input` | 114 | 从同一快照按标量契约提取字段 |
| `services/analysis/results/structured_pages.py#L37` · `structured_preview_page` | 170 | 分页映射与实际索引范围一致 |
| `services/analysis/results/topomap_3d.py#L136` · `_cached_montage_preview` | 92 | 预览键和通道顺序共同确定投影 |
| `services/analysis/results/topomap_3d_cortex.py#L35` · `_load_cortex_payload` | 104 | 受审资产的几何和索引联合校验 |
| `services/analysis/results/topomap_3d_cortex.py#L162` · `_load_fsaverage_ico6_display_mesh` | 114 | 显示网格的顶点、面和插值索引联合校验 |
| `services/analysis/runs/completed_run_window_fallback.py#L23` · `try_materialize_from_completed_run` | 117 | 整段回退资格与实际制品定位保持一致 |
| `services/analysis/runs/independent_spectral_reference.py#L72` · `validate` | 101 | 独立参考对比使用相同容差口径 |
| `services/analysis/runs/independent_spectral_reference.py#L174` · `_calculate_reference` | 86 | 参考路径保持独立，不复用生产结果 |
| `services/analysis/runs/offline_window_reuse.py#L56` · `provider` | 139 | 窗口提供器封装当前录音及租约状态 |
| `services/analysis/runs/offline_window_reuse.py#L196` · `publish_full_windows` | 179 | 物理制品写入和租约交接同属发布流程，SQL 已分离 |
| `services/analysis/runs/offline_window_reuse.py#L87` · `get_cached` | 105 | 捕获提供器的窗口身份和命中来源 |
| `services/analysis/runs/run_coverage.py#L21` · `validate_full_coverage` | 102 | 覆盖区间、帧计数和失败原因统一校验 |
| `services/analysis/runs/run_queue.py#L125` · `process_next` | 156 | 持久状态流转与 finally 释放由同一任务拥有 |
| `services/analysis/runs/runs.py#L77` · `create` | 119 | 同步创建流程保留身份解析与发布一致性 |
| `services/analysis/scientific_report_builder.py#L73` · `build_scientific_report_bundle` | 137 | 从冻结证据构造单一报告包 |
| `services/analysis/signal_quality_service.py#L175` · `_evaluate_channels` | 100 | 已分离读取、响应和导出，按导共享桥接对缓存 |
| `services/analysis/sleep_staging_service.py#L212` · `_execute_staging` | 141 | 分期模型调用与整段时间索引一致 |
| `services/analysis/source_localization_response.py#L123` · `build_source_localization_response` | 212 | 响应映射已独立，保留帧和聚合指标对齐 |
| `services/analysis/source_localization_sampling.py#L97` · `resample_clean_runs_and_sample_slots` | 205 | 连续片段重采样与槽位映射共用绝对时钟 |
| `services/analysis/source_localization_service.py#L123` · `_run_pipeline` | 146 | 保留资格、模型、求解和结果版本检查顺序 |
| `services/analysis/specparam_service.py#L90` · `analyze` | 261 | 已抽通道资格、标识和发布，保留拟合诊断与分段证据 |
| `services/analysis/spectral_analysis.py#L295` · `load_configured_spectrogram` | 88 | 统一配置解析后委托时频源 |
| `services/analysis/spectrogram_source.py#L18` · `_prepare_continuous_spectrogram_window` | 95 | 保持预处理上下文和目标窗对齐 |
| `services/analysis/spectrogram_source.py#L115` · `load_spectrogram` | 178 | 保留连续与有界来源契约差异 |
| `services/analysis/spectrum_contract.py#L99` · `build_spectrum_response` | 112 | 谱响应统一映射单位和来源 |
| `services/analysis/windows/dynamic_window_planning.py#L77` · `prepare` | 177 | 计划生成使用同一输入身份与光标 |
| `persistence/repositories/full_window_batch_publish.py#L28` · `claim_full_windows_batch` | 88 | 已迁到仓储，整批租约必须在一个事务认领 |
| `services/analysis/windows/on_demand_dynamic.py#L154` · `_admit_window` | 145 | 准入锁内维护窗口与消费者所有权 |
| `services/analysis/windows/on_demand_worker.py#L81` · `execute_window_job` | 197 | 任务租约、取消和最终清理由同一执行者负责 |
| `services/live_analysis/live_scalar_algorithms.py#L203` · `calculate` | 146 | 实时增量状态和采样端点共同推进 |
| `services/preprocessing/artifact_inspection.py#L79` · `inspect_recording_ica_components` | 183 | ICA 检查保留拟合身份与审查证据一致 |
| `services/preprocessing/artifact_references.py#L31` · `prepare_artifact_references` | 83 | 辅助通道角色与参考流时钟同时检查 |
| `services/preprocessing/artifact_removal_preparation.py#L23` · `prepare_broadband_ica_fit_matrix` | 85 | ICA 连续净段与训练矩阵行号一一对应 |
| `services/preprocessing/continuous_preprocessing.py#L41` · `load` | 159 | 连续源的内存与文件映射由同一会话持有 |
| `services/preprocessing/ica_fit_identity.py#L28` · `compute_ica_fit_fingerprint` | 89 | 所有影响拟合的字段按稳定顺序构造摘要 |
| `services/preprocessing/mapped_preprocessing.py#L17` · `mapped_preprocess` | 141 | 映射文件分块处理与临时资源统一释放 |
| `services/preprocessing/offline_scientific_preprocessing.py#L168` · `prepare_bounded_window` | 83 | 已拆独立缓存，保留上下文和质量策略选择 |
| `services/preprocessing/preprocessing_preview.py#L60` · `build_preprocessing_preview_window` | 178 | 预览与原始信号保持同窗同序 |
| `services/recordings/acquisition_analysis_signals.py#L242` · `_read_acquisition_signal_view` | 161 | 读取映射与采集参考共同决定输出列 |
| `services/recordings/recording_access.py#L323` · `_open_edf` | 84 | EDF 文件打开、通道校验、失败释放不可分离 |
| `services/recordings/recording_import.py#L137` · `_inspect` | 90 | 导入事实校验在登记前一次完成 |
| `services/recordings/recording_import_bindings.py#L71` · `_bind_export_channel_identity` | 103 | 导出身份绑定需逐通道验证来源 |
| `services/viewer/montage.py#L141` · `build_montage` | 94 | 导联公式解析和输出顺序一致 |
| `services/viewer/recording_signal_export.py#L94` · `_export` | 88 | 导出流与临时文件发布共享失败清理 |
| `services/viewer/recording_waveform.py#L72` · `load_window` | 109 | 显示窗口与因果滤波检查点共同维护 |
| `services/viewer/waveform_playback.py#L199` · `_run` | 81 | 回放会话循环独占时钟、信号和读取句柄 |

## 全算法接入模板与验收

新增算法时，先在所属入口声明下列事实，避免复制其他算法的默认参数。内置算法的版本、执行模式、角色、输入表示、预处理范围、窗口、参数 JSON Schema、质量与输出字段由 `official_capability_report` 从注册表生成。专项服务以对应请求模型、执行快照及响应模型为准，实时入口以 configure 返回的 LiveWindowPlan 和带 revision 的 LiveAnalysisEnvelope 为准。

| 声明 | 内置 PSD | 专项 SpikeNet2 | 实时个体化 BrainBeat |
|---|---|---|---|
| 身份与输入 | psd，按有序通道读取 V | spikenet2_ied，原始未投影物理通道，校验共同参考，19 路 EEG | brainbeat_individualized，Fz/Pz/Oz，按角色规则解析枕区，保留导联修订号 |
| 区间 | 文件绝对秒转半开样本，动态默认 10 秒，预热至少 4 秒 | 原始采样点映射至 128 Hz，128 点窗，步长由模型契约声明 | 采集会话样本计数，4 秒窗，1 秒步长，串行维护 iAPF 锁定状态 |
| 信号处理 | 公共离线预处理，默认 1–50 Hz，陷波可配置 | 专用带通陷波按请求，重采样、双极和 CAR、幅度抑制、P95 归一化 | 实时科学预处理，断点重置相关状态 |
| 参数与失效 | PsdConfig 验证，通道、频段或参考变化重新识别输入 | 模型、输入与滤波进入推理键，候选阈值只改变派生版本 | 配置与导联修订决定会话，禁止晚到帧覆盖新代次 |
| 结果及消费者 | 频率轴、功率密度、频段比例，图表及导出 | 运行、评分、候选与复核分开，源摘要和采样率随运行冻结 | 会话、代次、窗口、质量及指标，锁定前不得用先验冒充数值 |
| 证据 | test_builtin_algorithm_registry、test_real_recording_regression | test_spikenet2_backend、test_storage_recovery | test_live_analysis_coordinator、test_individualized_stateful |

所有接入都应声明默认值与显式覆盖优先级，固定参数拒绝覆盖。未知、未执行、数值零必须区分。新运行由 queued 到 running，再到完成、拒收、失败或取消，按入口支持的状态映射。直接请求允许省略排队，缓存复用保留原计算身份。实时会话的启动和停止独立于窗口的 warming_up、ready、partial、unavailable 和 overloaded。每次重试单独记录请求，异步发布前验证代次与所有权。

按以下顺序实施并验收。

1. 登记版本、模式、权威实现、允许依赖、来源和所有消费者。派生视图引用父结果。共用科学原语走公开接口。
2. 先补缺通道、重复角色、错单位、少一个采样点、非法参数、拒收和取消用例。实现后保留可复现样本及对照结果。
3. 核对实际设置、单位、质量、缓存输入和输出快照，更新 API、桌面与导出消费者，运行 `backend\.venv\Scripts\python.exe backend/scripts/check_architecture_governance.py --with-desktop`。
4. 对照 test_algorithm_admission 检查所有生产入口。当前 13 个内置算法均支持静态、动态和按需能力声明，实际开关另查部署配置。实时共 13 个入口，其中 2 个为派生地形图。专项与派生服务单独登记，不能与算法数相加。
