# 独立参考算法第二阶段验证（2026-12-02）

范围：meditation_feedback、brainbeat_individualized、fatigue_index、cortical_hai、增强 FAA，以及 TNK 执行路径退役。独立 IAPF 版本、核心公式、数值行为与预处理顺序冻结；锁定依赖使用其现有 30 s / 5 s 路径，累计三个合格候选取中位数。实现与自动化验收任务15/15完成；前后端最终完整运行均无失败，跳过项与人工验收限制如下。

## 已有证据

- 替代专项 `.artifacts/standalone-replacement-final.log`：89 passed，2 skipped（63.45 s）。覆盖真实录音回归、状态回放、四个参考模块 API/live、FAA period、live 类型契约与清缓存。跳过为环境锁定的 NumPy/SciPy digest 和 Windows 链接权限；未放宽科学阈值。
- 架构、目录注册、策略契约、预处理清理、历史 Run/API 和队列补充 `.artifacts/standalone-followup.log`：78 passed（17.51 s）。
- 后端 Gate `.artifacts/standalone-gate-final.log`：59 passed，1923 deselected（13.12 s）。旧 TNK 专用 gate 已随运行时删除，因此不沿用此前 60 项计数。
- 导出整理后的架构与 manifest 契约最终复验 `.artifacts/standalone-export-close.log`：41 passed（5.41 s）。
- 桌面最终定向 `.artifacts/standalone-desktop-scoped-final.log`：100 passed，0 failed，0 skipped（2 s）。包括四个参考模块、FAA live/period transport、目录/组合调度、导联重绑定与设备 SDK 隔离。最终批次重新编译独立 `bin/VerifyPhase2/` 输出目录，已移除临时跟踪代码。
- 当前结果契约 `.artifacts/standalone-boundary-final.log` 中 36 项通过；历史数值对照修复测试侧配置身份比较后在 `.artifacts/standalone-historical-final.log` 单独复验：24 passed，36 deselected。
- 全量、冷/热/倒序定位与静态末帧在同输入/同版本下数值与离散状态一致；损坏检查点冷重放后修复，取消不发布半成品；设置清缓存删除检查点且下次从首帧重放，保留来源和历史。
- 真实 WPF 合成录音 API 验证包括读取、统一预处理、持久化、分页预览与来源字节不变。部分状态回放用固定合格 IAPF 候选隔离状态测试；另有不使用替身的真实 live IAPF 锁定集成用例。
- 并发全量与定位各自持有状态，后台全量在首帧暂停期间定位可独立完成；取消定位订阅不会取消后台任务。检查点仅发布阶段加锁，不锁住整段科学计算。
- raw/flat 独立 log-EMA，拟合失败只使当前 flat 缺值并保留历史；Fz 非有限值不抹掉健康 Pz/Oz 或共享锁。锁前 prior_10hz 不作为正式数值。

## 退役与冻结证据

TNK builtin、算法包、reference 包、TFLite 资产、专用 API/workbench 与 WPF 视图/VM/注册已删除。清除唯一消费方后移除 `ai-edge-litert`，通过 `uv lock --offline` 同步锁文件，保留其他算法需要的 ONNX/ICA 依赖；不卸载本机共享环境中的已安装包。活动生产代码中的 TNK 引用只保留退役 ID 判断和旧任务恢复围栏；历史 SQLite 行、原始录音、产物、迁移及冻结夹具保留。历史 TNK 结果访问返回 410/`RETIRED_ALGORITHM_UNAVAILABLE`，旧专用 workbench 返回 404；通用元数据仍可读取，读取不会改写存储配置或摘要。

新增 `backend/tests/fixtures/algorithm-result-boundary-20261202.json/.npz`，不覆盖 20261201 或旧 v4 证据。生成器先执行独立参考和历史数值对照，拒绝覆盖已有证据。配置移除退役 `tnk_role_mapping`、显式增加 `discard_s=0`，FAA 身份从 v2 升至 v3，导致配置摘要有意变化；测试只在历史比较副本中还原旧配置身份，不在生产提供旧格式转换。六个既有算法的 24 项历史数值对照通过。

固定 30 s/五电极的私有录音回归工具现覆盖九个原有算法、36 个 static/dynamic/clean/rejected 场景；该输入不足以建立新的三候选后枕锁，因此升级后的个体化 BrainBeat 改由 `test_individualized_integration.py` 和状态专项覆盖，不宣称旧短夹具已验证新状态指标。

## 收口修复与产品边界

- Review 的 `meditation_feedback`、`fatigue_index`、`brainbeat_individualized` 按需窗口原先只更新游标，现在从返回数组和状态证据投影数值；缺窗口时清空旧值，已有 Full Run 不被单窗覆盖。三算法工作区级回归包含首窗、游标尚未到达、缺数组与清空响应。
- 桌面挂起的托管栈位于正式 `App.OnExit` 的同步清理。原测试宿主调用正式 `App.InitializeComponent()`，随后泵送 Dispatcher，导致排队的正式 `OnStartup` 启动后端/设备工作区并改变关闭模式；测试关窗误入正式退出路径。现将原样式移入共享 `ApplicationResources.xaml`，测试只用 plain WPF Application 加载同一资源，显式关闭模式，不执行正式应用启动/退出。窗口关闭、注释窗口、按需预览及宿主存活的 7 项定向回归通过。共享控件字典显式合并自身需要的品牌色，避免资源加载期间依赖尚未挂入 Application 的兄弟字典。
- 校准保存通知可能来自后台线程；采集与回溯波形控件现在各自在所属 Dispatcher 更新物理屏幕比例，避免跨线程窗口访问。两种控件的后台通知回归及既有校准用例共 14 项通过。
- 后端完整运行另外定位到两处收尾问题：官方模块数量断言从旧 11 更新为当前 13；通用分析分页没有官方算法元数据时，响应模型允许 `official=null`，与已有服务输出一致。官方结果仍返回完整元数据，不增设旧结果转换。分页/信号来源/真实快照参考等 61 项定向复验通过。
- 实时 `reference_identity` 从导联内嵌 `ChannelConfigurationSnapshot.HardwareReferenceElectrodeLocation` 获取真实硬件参考名；未提供时保持 unknown/null，不再以采集会话 UUID 冒充电极名称。覆盖 cortical_hai、共用个体化路径和 FAA，定向契约 24 passed。
- 保留既定锁前策略：三个合格候选末端为 30/35/40 s，40 s 当帧可以成为首个有效指标帧。理想连续合格输入下，EMA 三帧最早约 42 s、稳定性八帧最早约 47 s；冥想放松度/空间分布及相应降级综合分可在锁定当帧就绪，并非所有分量统一等待到 48 s。坏候选/坏指标帧会延迟就绪。分析区间从自身起点建立状态，短于 40 s 不发布正式个体化数值，静态末帧同样遵循此规则；WPF 明示锁定/预热等待，不用 10 Hz 先验填充曲线。
- 保留 Fz/Pz/Oz（或 O1+O2 虚拟 Oz）完整角色要求。BrainBeat 的 Fz/Pz 指标还依赖后枕锁；cortical_hai 仍按声明的三角色输出。缺电极不静默降级；已存在电极当前质量失败继续按通道隔离，不与缺电极混为一谈。

## 最终完整验收

- 后端最终完整运行 `.artifacts/standalone-backend-complete-final.log`：1986 passed、0 failed、2 skipped、9 warnings（571.89 s / 9 min 31 s），包含 Gate。两个跳过项为固定 NumPy/SciPy 环境的 Welch digest 和 Windows 链接权限；警告为上游弃用、退化数值测试、小电极数插值与测试文件日期头等，未屏蔽警告或放宽科学阈值。
- 桌面最终完整运行 `.artifacts/standalone-desktop-complete-accepted.log`：1852 passed、0 failed、1 skipped（1 min 19 s），含窗口生命周期、资源实例化和后台校准通知；跳过为未配置真实录音 HTTP 导出验收。编译使用独立 `bin/VerifyPhase2/`，避免覆盖正在运行的桌面进程。
- 文件规模检查、`git diff --check`、回放架构边界、`uv lock --check --offline --project backend` 与 OpenSpec 严格校验通过。两处波形控件为600/598行，保持已评审的600行上限并更新职责说明；本次增加所属 Dispatcher 的通知交接，没有新增科学计算或复制状态。
- 已清理改动文件的 LF 转换警告，冻结 JSON/NPZ 科学证据未为行尾而改写；`.artifacts/` 与 `TestResults/` 均被忽略，Git 跟踪与待加入列表中无这些诊断产物。

任务4.2已关闭，进度15/15。前次失败/挂起日志仅用于缺陷追踪，不代替上述最终完整运行。

未做真实设备、WebSocket 到 Dispatcher/SciChart 的人工端到端验收，未完成安装包启动验收；本记录不构成临床验证。

## 重跑入口

从仓库根目录运行；日志是本机诊断产物，不纳入 Git：

```powershell
backend/.venv/Scripts/python.exe -m pytest -c backend/pyproject.toml backend/tests/test_individualized_stateful.py backend/tests/test_individualized_integration.py backend/tests/test_cortical_hai.py backend/tests/test_live_standalone_contracts.py backend/tests/test_faa_periods.py -q
backend/.venv/Scripts/python.exe -m pytest -c backend/pyproject.toml backend/tests/test_result_boundary_baseline.py -q
backend/.venv/Scripts/python.exe -m pytest -c backend/pyproject.toml backend/tests -q
backend/.venv/Scripts/python.exe -m pytest -c backend/pyproject.toml backend/tests -m gate -q
dotnet test desktop-client/BrainPlatform.Desktop.Tests/BrainPlatform.Desktop.Tests.csproj -c Release -p:BaseOutputPath=bin/VerifyPhase2/ --blame-hang-timeout 30s --blame-hang-dump-type none
backend/.venv/Scripts/python.exe backend/scripts/check_file_sizes.py
openspec validate replace-tnk-with-standalone-eeg-process-algorithms --strict
git diff --check
```

## 合成实时耗时

`.artifacts/standalone-live-benchmark.json`：90 s、500 Hz、五个必需角色、五卡顺序执行，启用 Python tracemalloc。预处理有界共享，所有数据窗口末端新推进，不复用全量结果。

| 模块 | 调用数 | P95 ms |
| --- | ---: | ---: |
| meditation_feedback | 87 | 15.02 |
| brainbeat_individualized | 87 | 34.88 |
| fatigue_index | 87 | 8.02 |
| cortical_hai | 13 | 96.45 |
| faa | 71 | 8.93 |

Python 跟踪当前/峰值 2.72 / 6.74 MiB，不代表进程 RSS 或全部 native 分配。预处理缓存 16 项/上限16。此测量不包含设备、WebSocket、Dispatcher、SciChart 或并发调度端到端延迟。

## 实时身份

五个新滚动适配器带 montage_revision / generation，后端配置切换增加执行代次；状态指标另有 state_epoch 表达断流后的状态重置。C# 在投影前校验身份、单位、有限/null、样本/时间范围；旧执行代次不可覆盖新卡片。FAA 时段报告用独立 period_id、generation、明确起止样本；WPF 自有取消代次与后端对象身份共同拦截迟到结果，与滚动序列分开。

TNK退役实现、历史读取与最终完整自动化验收已通过；人工硬件、真实HTTP导出和安装包验收限制如上。当前任务状态与最终日志对应，不将自动化通过扩大解释为这些人工验收已完成。
