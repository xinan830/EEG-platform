# 算法实现地图

所有路径相对仓库根目录。目录参数 `<id>` 表示具体算法包，不是通配加载或插件入口；两个 Brainbeat ID 共用 `brainbeat/` 包，公共 ID 与包路径对应见[执行清单](official-algorithm-execution-inventory.md)。

| 职责 | 路径 |
| --- | --- |
| 10 个独立算法身份、参数和计算 | `backend/app/algorithms/<id>/` |
| 官方目录组合；含 TNK 指标组运行时适配器 | `backend/app/algorithms/builtin_modules.py`、`backend/app/algorithms/tnk/runtime.py` |
| typed 输入/结果、能力及校验 | `backend/app/algorithm_runtime/` |
| 记录到算法输入的适配 | `backend/app/services/analysis/algorithm_recording_context.py` |
| 连续预处理与谱服务 | `backend/app/services/analysis/spectral_analysis.py` |
| IAPF ROI 与虚拟 Oz 来源 | `backend/app/algorithms/iapf/posterior_roi.py`、`backend/app/services/analysis/posterior_roi_source.py` |
| IAPF 单窗拟合诊断读取 | `backend/app/services/analysis/results/iapf_fit.py`、`backend/app/models/iapf_fit.py` |
| WPF 唯一双谱拟合视图与状态 | `desktop-client/BrainPlatform.Desktop/Modules/Algorithms/Views/Iapf/IapfFitView.xaml`、`ViewModels/Iapf/IapfFitViewModel.cs`（同 Algorithms 模块） |
| 共享谱计算及 band power | `backend/app/scientific/primitives/spectral.py` |
| Run 入口和生命周期 | `backend/app/api/runs.py`、`backend/app/services/analysis/runs/runs.py` |
| 按需窗口 HTTP | `backend/app/api/analysis_windows.py` |
| 通用结果序列化 | `backend/app/services/analysis/runs/run_result_serialization.py` |
| 当前结果格式边界 | `backend/app/models/current_algorithm_result.py` |
| WPF 算法工作区 | `desktop-client/BrainPlatform.Desktop/Modules/Algorithms/` |
| WPF UI/detail 注册 | `desktop-client/BrainPlatform.Desktop/Modules/Algorithms/ViewModels/Shared/AlgorithmUiRegistry.cs` |
| WPF Run handler 注册 | `desktop-client/BrainPlatform.Desktop/Modules/Algorithms/ViewModels/Shared/AlgorithmRunResultHandlerRegistry.cs` |
| WPF Review 面板独立注册；逐项范围见[接入状态表](review-adapter-onboarding.md) | `desktop-client/BrainPlatform.Desktop/Modules/Review/Analysis/ReviewAlgorithmPanels.cs` |
| 基于记录的导联候选 | `desktop-client/BrainPlatform.Desktop/Modules/Review/Montages/RecordingMontageCatalog.cs` |

新增算法遵循[作者指南](official-algorithm-development.md)，不在通用层加入按 ID 分支的公式。出现新输入来源或结果形状时，单独扩展 typed 契约。

排查依次核对：请求/Run/window → 源 checksum → 导联快照与角色顺序 → 样本范围/滤波身份 → 模块中间量与质量门 → artifact 与 WPF 投影。历史报告中的旧路径不作为当前入口。
