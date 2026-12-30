# EEG 科研平台系统架构

平台在本机运行。WPF 管设备、原始记录与用户交互，Python 后端管科学计算和结果管理。两端通过 HTTP 和 WebSocket 交换请求、进度和数据。下图表示数据流，箭头不代表源码依赖。

```mermaid
flowchart TB
  subgraph Desktop["WPF 桌面"]
    Device["设备采集与会话"] --> Writer["原始样本和事件写入"]
    Device --> Live["实时样本流"]
    UI["项目、导入与回溯工作区"] --> Time["时间协调与面板调度"]
    Display["波形和结果视图"]
  end
  Files["EDF / BDF / 支持的 MAT"] --> Import["导入校验与通道身份"]
  UI --> Import
  Writer --> Source["录音文件和元数据"]
  Import --> Source
  Time --> API["FastAPI 请求与会话"]
  Live --> API
  API --> Read["按样本读取与通道选择"]
  Source --> Read
  Read --> View["阅图导联与显示滤波"]
  View --> Display
  Read --> Prep["公共科学预处理"]
  Read --> Special["模型或生理信号专用输入"]
  API --> RT["实时缓冲与窗口调度"]
  RT --> LiveScience["实时科学处理与计算"]
  LiveScience --> Display
  Prep --> Builtin["内置算法运行时"]
  Prep --> Research["专项科研服务"]
  Special --> Research
  Builtin --> Results["运行结果、质量状态与执行证据"]
  Research --> Results
  Results --> Display
  Results --> Export["比较、批处理、报告和导出"]
  Results --> Store["SQLite 索引与结果文件"]
```

## 沿一次分析追查

| 要回答的问题 | 责任与代码入口 |
| --- | --- |
| 数据从哪里来 | [采集和回溯](desktop-acquisition-review.md)负责设备会话、写入和显示队列。导入时保留源标签、源列和采样信息。项目与回收站见 [workspace](../../backend/app/services/workspace)。 |
| 算法读到哪些数 | [录音读取器](../../backend/app/services/recordings/recording_samples.py)按样本范围读出 float64 伏特数据并报告缺口。源列、通道身份、显示名称和参考公式分别核查。隐藏曲线不能作为算法排除通道的证据。 |
| 计算的是哪一段 | [桌面窗口解析器](../../desktop-client/BrainPlatform.Desktop/Modules/Review/Analysis/Linking/ReviewWindowResolver.cs)将秒对齐为录音绝对样本区间 `[start, stop)`。游标跟随窗以末端对齐，边界处平移。显式选区保留用户范围。[运行时](../../backend/app/algorithm_runtime/windows.py)再处理最小窗、步长和预热。 |
| 信号如何处理 | [显示服务](../../backend/app/services/viewer)负责阅图。[公共预处理](../../backend/app/services/preprocessing)区分连续处理与带上下文的局部处理，按配置应用参考、滤波、坏道坏段和已确认的 ICA。检查实际步骤和版本，不能仅看界面开关。 |
| 谁决定计算方式 | [注册与运行时](../../backend/app/algorithm_runtime)负责版本、参数、时间窗和输出契约。[算法模块](../../backend/app/algorithms)与[共享科学原语](../../backend/app/scientific)负责公式与质量规则。[分析服务](../../backend/app/services/analysis)负责任务、缓存、专用输入和结果编排。 |
| 结果如何保留 | [持久化层](../../backend/app/persistence)维护数据库迁移、事务、运行与文件引用。[结果服务](../../backend/app/services/analysis/results)关联父结果、配置和执行证据。同步请求及实时更新不一定生成持久化 Run。 |
| 失败怎么查 | 从桌面操作标识找到对应请求或会话，再按运行 ID、窗口代次和错误码定位失败阶段。核对源摘要、导联、算法版本、请求范围、有效范围和产物。见[排障与恢复](../operations/troubleshooting-and-recovery.md)。 |

## 三类计算入口

| 入口 | 当前覆盖 | 主要边界 |
| --- | --- | --- |
| [内置注册表](../../backend/app/algorithms/builtin_modules.py) | 13 个 ID，包含 PSD、RBP、STFT、频段比、峰频、IAPF、Theta/Beta、FAA、经典与个体化 BrainBeat、冥想、疲劳、皮质 HAI | 静态、全段动态、按需。按需部署开关与缓存复用方向单独检查。 |
| [实时协调器](../../backend/app/services/live_analysis) | 11 个与内置同名的入口，另有 PSD 和 RBP 两个派生地形图 | 共享样本时钟，区分普通窗口与串行逐帧路径。预热、过载或单窗无效不等同于会话终止。 |
| [专项及派生服务](../../backend/app/services/analysis) | 频谱分解、熵、PAC、连接、微状态、CAP、HMM、源定位、MRI、睡眠、SpikeNet2、比较与批处理等 | 各自保留矩阵、历元、模型评分和资产依赖。服务数、算法数与面板数不可相加。 |

**预处理的例外。** SpikeNet2 从未投影的原始通道构造模型输入，按模型电极顺序进行专用滤波、重采样和单位转换。睡眠分期按生理身份选取宽带信号，微结构分析还要关联分期版本。实时科学计算使用采集样本缓冲。三者都不能用屏幕上绘制的波形替代输入。

**读结果的例子。** 在 100 秒录音上，80 秒游标向前取 30 秒得到 `[50, 80)`。250 Hz 时对应样本 `[12500, 20000)`。若两个算法按这段发起请求，仍须分别检查完整历元、拒收段与有效通道。未记录有效时长应显示未知，零有效样本和数值为零也要分开。

## 维护入口

- [桌面模块边界](desktop-client-module-boundaries.md) · [后端职责表与新增算法模板](backend-module-boundaries.md) · [科学实现归属](scientific-backend-ownership.md)
- [生产接入检查](../../backend/tests/test_algorithm_admission.py) · [治理检查脚本](../../backend/scripts/check_architecture_governance.py) · [发布构建](../../build_release.ps1)
- [科研可信度验证记录](../../openspec/changes/advance-eeg-research-readiness/verification.md) · [AI 助手与 ERP 前置评估](../plans/ai-assistant-and-erp-readiness-assessment.md)

架构图描述当前实现。单次测试覆盖和未验收范围单独登记在对应变更的验收记录中。
