# Phase 1 面板入口、有效证据与参数继承矩阵（Tasks 1.1 / 2.5）

生成日期：2026-12-18\
适用范围：`unify-eeg-analysis-and-comparison` 阶段一（12 个回溯分析面板）

## 一、接口入口与有效证据核对表

| 批次 | 面板 (`algorithm_id`) | 接口类型 | 后端请求模型 / 端点 | 时间窗与采样规则 | 单位 | 质量门 | 既缺证据（通过 `effective_evidence` 补齐） |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1a | `psd` | 官方 Run + 按需窗口 | `RunCreateRequest` / `DynamicWindowRequest`；`POST /api/runs/ensure`、`window-preview`、`psd-summary`、`topomap` | 全段汇总 + 游标窗（floor 对齐） | µV²/Hz | Welch 段数 / 坏段掩码 | `effective_start_s/end_s`、`effective_channels`、`selected_reference`、`preprocessing_identity`、`input_digest` |
| 1a | `rbp` | 官方 Run + 按需窗口 | 同上；`structured-preview-page`、`window-preview`、`topomap` | 全段窗网格 + 游标切片 | 相对比例 / µV² | 同上 | 同上 |
| 1a | `stft` | 官方 Run | 同上；`structured-preview-page`、`window-preview` | 固定 1–50 Hz、单导通道窗切片 | dB | 同上 | 同上 |
| 1a | `specparam` | 专用接口 | `SpecparamAnalyzeRequest`；`POST /api/recordings/{id}/specparam/analyze` | `[start_s, start_s + window_s)`（≥ 4 s） | log10(µV²/Hz) / 无量纲 | 四层质量门 + 分半稳定性 | `effective_start_s/end_s`、`effective_channels`、`selected_reference`、`preprocessing_identity`、`input_digest` |
| 1a | `source_localization` | 专用接口 | `SourceLocalizationRequest`；`POST /api/recordings/{id}/source-localization/analyze` | 半开窗 `[start_s, end_s)`，4–60 s（Delta ≥ 10 s、Theta ≥ 5 s） | sLORETA RMS / Mean（无量纲） | 资产/许可/几何/仿真门禁 + 19 导 + CAR + 有效比例 | 已具备 typed DTO；补充 `input_digest` 与 `effective_evidence` |
| 1b | `connectivity` | 专用接口 | `ConnectivityWindowRequest`；`POST /api/recordings/{id}/connectivity/window` | 居中窗（Delta ≥ 25 s，其他 ≥ 2 s） | [0, 1] 无量纲 | 有效采样、通道角色 | `effective_start_s/end_s`、`effective_channels`、`selected_reference`、`preprocessing_identity`、`input_digest` |
| 1b | `dynamic_connectivity` | 专用接口 | `DynamicConnectivityStatesRequest`；`POST /api/recordings/{id}/connectivity/states` | `start_s` 至 `end_s`（Delta 窗 ≥ 25 s，≥ 2 滑窗） | 状态矩阵 / 占空比 | 有效窗数 + 轮廓系数 | `effective_start_s/end_s`、`effective_channels`、`selected_reference`、`preprocessing_identity`、`input_digest` |
| 1b | `envelope_cap` | 专用接口 | `EnvelopeCapAnalyzeRequest`；`POST /api/recordings/{id}/envelope-cap/analyze` | `start_s` 至 `end_s`（≥ 30 s） | 标准化包络 / 占空比 | 有效样本比例 + 聚类稳定性 | 同上 |
| 1b | `gaussian_hmm` | 专用接口 | `GaussianHmmAnalyzeRequest`；`POST /api/recordings/{id}/gaussian-hmm/analyze` | `start_s` 至 `end_s`（≥ 30 s） | 状态概率 / 占空比 | EM 收敛判定 + 有效样本比例 | 同上 |
| 1c | `entropy` | 专用接口 | `EntropyAnalyzeRequest`；`POST /api/recordings/{id}/entropy/analyze` | 居中窗（≥ 20 s，子窗 10 s / 步长 5 s） | [0, 1] 归一化熵 | 每通道 ≥ 3 有效子窗 | 同上 |
| 1c | `microstates` | 专用接口 | `MicrostatesAnalyzeRequest`；`POST /api/recordings/{id}/microstates/analyze` | 居中窗（≥ 10 s，2–20 或 1–40 Hz） | GFP / 占空比 / 转移率 | CAR 投影 + GEV + 有效样本比例 | 同上 |
| 1c | `pac` | 专用接口 | `PacAnalyzeRequest`；`POST /api/recordings/{id}/pac/analyze` | 居中窗（≥ 10 s，18 相位箱） | Tort MI / p / BH-FDR q | 分段保护 + surrogate 检验 | 同上 |

## 二、跨面板参数继承、独立保留与解除联动规则

1. **默认独立**：所有面板默认不自动联动；仅当用户通过 `联动到…` 或标题栏 `🔗` 显式预览并确认后生效。
2. **字段级继承与独立边界**：
   - **时间窗 (`TimeWindow`)**：锁定后目标面板脱离波形播放游标和拖拽刷新；不满足目标最短/最长时长（如源定位 <4 s 或 >60 s、Delta 连接 <25 s、CAP/HMM <30 s）时在预览中直接阻断并给出显式改窗入口，禁止偷换窗口。
   - **频段 (`FrequencyBand`)**：
     - 仅有候选峰中心（如 `10.2 Hz`）无明确上下界时，**阻断**直接套用到滤波型目标（如 3D 源定位），要求用户先补充上下界；
     - 观察频段**不覆盖** Specparam 的宽频拟合域（如 2–40 Hz）、PAC 的相位/幅值双频网格、Entropy 的固定 1–40 Hz 谱熵定义或 STFT 1–50 Hz 范围；
     - 连接 / CAP / HMM 仅映射标准五频段（Delta/Theta/Alpha/Beta/Gamma），自定义频段不强行映射；
     - 微状态仅映射 `2–20 Hz` 或 `1–40 Hz`。
   - **通道 (`FocusChannel`)**：
     - PSD、Specparam、Entropy 仅切换观察焦点通道，不重算多导底层结果；
     - STFT 与 PAC 可在目标可选通道内切换单导计算通道；无匹配通道时标 `Unsupported`，**禁止默认跳回 Fp1**；
     - 3D 源定位始终使用有效 19 导皮层集合 + 平均参考投影（CAR），单导焦点（如 O1）仅作观察说明，不作单导反演。
3. **解除联动与来源关闭**：
   - 目标面板顶部淡蓝联动条提供单字段解除（`×时间`、`×频段`、`×通道`）及整项 `解除`；解除时间后恢复由播放游标/面板自身档位控制。
   - 来源面板关闭后，跟随目标自动冻结最后有效配置并标记 `来源已关闭（已冻结）`，不清空已有合法结果。
