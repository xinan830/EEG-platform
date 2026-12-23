# 回溯调度验收 · 2026-12-23

基线 0e4e0c6e，含本地已有未提交的回溯改动。验证范围是输入保持、区间、并发、失败恢复。不以调度成功推断科学精度。未变更后端算法、真实通道身份、导联公式、头模、MRI 或存储结构。

## 注册与控制

| 基础能力 | 面板 | 主游标行为 |
|---|---|---|
| 查表，支持显式区间 | PSD、RBP、STFT | 使用后端定义的已完成窗；锁定时使用指定样本窗 |
| 查表 / 显示 | 频段数值、自定义频段、FAA、IAPF、Theta/Beta、经典 BrainBeat、冥想反馈、疲劳、个体 BrainBeat、皮质 HAI、睡眠分期 | 选取结果、更新指示位置或准备查表数据 |
| 按窗即时 | 功能连接、Specparam、熵值、PAC、3D 源定位 | 默认手动；启用跟随后选点或松手求解，播放暂缓 |
| 区间状态 | 微状态、动态连接、CAP、Gaussian-HMM | 已有结果按时间定位，重算遵循按窗规则 |

时间控制与基础能力正交。单次应用固定窗口，持续跟随继承来源已接受的区间。来源显式覆盖并具有时间跟随者时，由主游标平移整组窗口。来源关闭冻结，解除恢复独立控制。相同窗内重复游标不重算，显式重试允许重新提交。失败或未完成结果不可固定至对比。

## 真实 EDF

本地原始文件摘要前缀 d52b02b23d89，28 导、1000 Hz、149982 点。独立临时库，沿用 run_source_localization_real_trial 的导入与快照构造；新增测试目录内的分析导联描述 REF(Cz)，逐导正端减 Cz、去掉 Cz 自减项。EDF 哈希前后一致。无人工 ICA 决策注入。预处理关为无坏段拒收，开为 reject / 120 µV，两者均保留 50 Hz 陷波。窗口 [10,70) 秒，源定位 Alpha / RMS / 5 帧，PAC 选 O1、100 次置换。谱类走正式 Algorithm 的 resolve_inputs 和 execute_static（O1），其余走正式分析服务。核对了返回范围及可用性，未对每个数值做独立重算。

| 分组 | REF 关 | REF 开 | AVG 关 | AVG 开 | Cz 关 | Cz 开 |
|---|---|---|---|---|---|---|
| PSD、RBP、STFT、熵、FOOOF、PAC | 6 | 6 | 6 | 6 | 6 | 6 |
| 静态连接 | 1 | 坏段 | 1 | 坏段 | 公式限制 | 公式限制 |
| 动态连接 | 1 | 有效窗不足 | 1 | 1 | 公式限制 | 公式限制 |
| CAP、HMM、微状态 | 3 | 3 | 3 | 3 | 公式限制 | 公式限制 |
| 3D 源定位 | 1 | 1 | 1 | 1 | 18/19 | 18/19 |
| 返回结果 / 12 | 12 | 10 | 12 | 11 | 6 | 6 |

共 57/72 返回结果，15/72 被门禁阻断，不能计作成功。REF 开时动态连接有效窗 3 个，少于请求状态数 4。保持 120 µV 拒收，REF 与 AVG 补跑静态 [2,12) 秒均有 5 个有效分段；动态 [0,140) 秒均返回该范围。补跑未覆盖原阻断记录。

Cz 参考经过科学通道筛选后有 18 个输出，现有网络和微状态单电极公式检查只接纳硬件参考或均值参考；模板要求完整 19 导。未把 Cz 静默改成 REF / AVG。另试 M1 作为负端时，这份 EDF 的 M1 身份不满足输入筛选，依赖它的导联全部被排除，部分服务返回 prepared-source channels and units must align。未人工改写通道身份。此为额外负例，不计入 Cz 行。

## 桌面验证

ReviewCursorConsistencyTests 的 12 × 3 × 2 矩阵使用受控客户端和导联快照，检查 [50,80) 单次锁定、拖动、播放、暂停、跳转、切换在线显示导联后的分析摘要和解除。在线导联是临时波形显示设置，独立于已注册的 REF、AVG、REF(Cz) 分析参考。测试替身用于检查调度，不能替代真实数据计算或逐个窗口的人工目视操作。

ReviewLinkedCursorTests 另测 32 秒打开 RBP、零长窗口拦截、跟随组平移、反复拖动、慢速目标、迟到地形图、来源关闭与解绑。ReviewPanelLoadingStateTests 验证失败后重试恢复，ReviewUnifiedCursorPolicyTests 核验注册、半采样和首尾。

真实 HTTP 导出使用本地回环临时服务、临时存储与临时输出目录，配置 BRAIN_PLATFORM_EXPORT_RECORDING、BRAIN_PLATFORM_EXPORT_OUTPUT、BRAIN_PLATFORM_EXPORT_BACKEND。独立导出测试通过，EDF/BDF 核对 28 导、149982 点，原始 manifest 和采样文件摘要不变，服务已退出。

## 任务与实现对应

路径相对 desktop-client/BrainPlatform.Desktop/Modules/Review。

| 任务 | 统一入口与职责 |
|---|---|
| 1.1 | Analysis/ReviewPanelCursorPolicy.cs 管理 23 个面板、12 个联动目标及独立面板能力；卡片构造拒绝未登记 ID。 |
| 2.1 | ViewModels/RecordingReviewViewModel.Navigation.cs → WindowCursor.cs 的 DispatchCursor，区分点击、拖动预览和松手、播放、暂停、联动提交。 |
| 2.2 | Analysis/Linking/ReviewWindowResolver.cs 负责整数采样点对齐、边界和时长校验；普通窗、联动预览和工作台布局恢复共用。 |
| 3.1 | Analysis/Linking/ReviewAnalysisLinkCoordinator.cs 与 ReviewLinkDispatchState.cs 维护控制权、来源版本和延后通知；联动初次应用、持续跟随及布局恢复共用提交路径。 |
| 3.2 | ViewModels/RecordingReviewViewModel.WindowResults.cs 和 Analysis/ReviewWindowRequestLane.cs 统一九个求解器的请求管理。各面板独立处理，只保留运行项和最新待执行项；旧响应失效。 |
| 4.1 | Analysis/ReviewAnalysisCardViewModel.Loading.cs 投影结果状态，18 个面板视图接入统一提示和重试入口，部分视图由多个面板复用。 |
| 5.1、5.2 | 桌面受控矩阵 72 组通过；另见上文真实 EDF 成功与阻断分项，两者分开统计。 |

## 工程检查

- 配置上述三个导出环境变量及临时后端，执行 `dotnet test desktop-client/BrainPlatform.Desktop.Tests/BrainPlatform.Desktop.Tests.csproj -c Release --no-restore --nologo -p:OutputPath=bin/UnifiedDispatch/Release/`：2120 通过，0 失败，0 跳过。退出后核实临时后端停止、源数据摘要未变。
- `backend/.venv/Scripts/python.exe backend/scripts/check_file_sizes.py`、`git -c core.safecrlf=false diff --check`、`openspec validate unify-review-panel-dispatch --strict --no-interactive`：通过。

## 二次统一整改（阶段 6–10，2026-12-23）

本轮在上一轮基础上复核 15 项问题，范围是桌面回溯调度、联动及比较展示。上文 2120 项是前一轮全桌面基线，不作为本轮改动的测试数。

| 编号 | 修复与核验重点 |
|---|---|
| 01、04、05 | 来源无结果时不再构造默认 20 秒窗口；用户可显式指定窗口，待实际结果确认后传播。拒绝没有可应用字段的目标，按有效字段建立跟随；预览区别候选导联与后端实际入算通道。 |
| 02、08 | 科学输入变动立即撤销失效结果的使用资格。手动模式采用半开区间，50 秒有效、70 秒已离开 [50,70)。 |
| 06、07 | 区分用户编辑与程序回填：手动修改频段或焦点只释放对应字段；保留独立时间锁，程序切换通道不误解绑。 |
| 09、10 | 拖动按来源是否依赖主游标决定取消；源地形图未完成或返回区间不符时不发布。检查慢目标、迟到地形图、解除与同窗再试。 |
| 11、12、13 | 9 个按窗求解器在取消后停止等待旧调用；频谱准备、重绑与结果采纳受请求有效期约束。验证旧传输未结束时新请求可启动、来源失败不改变目标、目标失败可在原弹窗重试。停止等待不代表后端任务立即终止。 |
| 03、14 | 四联预设以 PSD 的真实 20 秒窗启动，60 秒处四面板核对 [50,70)，移至 110 秒时核对两路求解请求。验证保存和恢复 PSD 范围、焦点、跟随和 8.25–12.75 Hz 自定义频段。 |
| 15 | 移除单指标 200 行展示上限，用 231 行确认最后一行可见。 |

- Release 回溯测试：沿用上文临时导出环境，在测试命令后加筛选参数 `--filter FullyQualifiedName~BrainPlatform.Desktop.Tests.Review`。最终 **894 通过，0 失败，0 跳过**（46 秒）；临时服务已退出，源录音 manifest 与采样文件哈希不变。
- 修正测试环境：RBP 使用与模拟数据一致的 500 Hz 采样率及满足静态连接下限的 10 秒窗；模拟源定位客户端绑定请求的导联和窗口、匹配门禁摘要，并在测试实例内提供皮层样本。四联与 3D 的 6 个参考/预处理组合增加结果可用性断言，避免只统计请求次数。生产仍加载原 fsaverage 资产并校验身份。
- 72 组是桌面受控调度矩阵。未重复运行真实 EDF 科学计算矩阵，前述 57 个返回、15 个受限的结论仍单列；未代替人工 ICA 审核或实机图形交互验收。
- 文件规模、Git 差异格式、OpenSpec 严格检查通过。原有规模评审提示仍保留。
