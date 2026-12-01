# Proposal

## Why

当前平台 IAPF 用排除 Alpha 区后的直线拟合估计 1/f 背景，再从残差选峰；参考实现使用 specparam 联合拟合非周期背景和周期峰，并提供拟合谱与诊断图。升级后 IAPF 结果应更易检查和解释，同时让依赖 IAPF 的个体化 BrainBeat、Theta/Beta 与独立 IAPF 使用同一个估计核心。

## What Changes

- 以 specparam 替换 IAPF 当前的非周期直线拟合与残差选峰，复刻参考实现的 3–30 Hz 联合拟合、7–13 Hz Alpha 峰选择、CoG、拟合门和证据；拟合质量失败仍返回 null 与结构化原因，不采用参考应用的 10 Hz 显示回退。
- 保持平台统一的 1–50 Hz 零相位预处理、现有陷波配置、共享 4 s Hann / 50% 重叠 Welch 与质量门；不引入参考实现单独的滤波或坏段预处理。
- 后端返回有限、可验证、带单位和频率轴的原始 PSD、非周期拟合、模型拟合及去 1/f 展示数据；WPF 在 IAPF 详情区呈现拟合诊断图，以只读后枕 ROI 徽章替代单通道选择，独立详情与回顾仅呈现双谱拟合，按时间游标选择已完成窗口；采集仍呈现动态趋势。
- BrainBeat 与 Theta/Beta 的个体化模式复用新 IAPF 核心，保留各自频带公式；同步更新科学版本、实现身份、缓存身份、清单和独立数值审计。
- 变更只影响新版本计算；历史 Run 保持原样，不添加旧结果重算或兼容执行器。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `analysis/official-algorithm-execution`：更新 IAPF 估计核心、拟合质量与输出证据，并规定个体化下游使用当前 IAPF。
- `desktop/wpf-official-algorithms`：要求 IAPF 详情呈现后端提供的谱拟合图和诊断，同时明确后枕 ROI、窗口选择和采集趋势的采用值/拒绝语义。

## Impact

- 后端：`app.algorithms.iapf`、个体化 BrainBeat / Theta-Beta 调用、动态实时 IAPF、官方清单与证据序列化；`specparam` 已在 `backend/pyproject.toml` 声明，无需新增依赖。
- 桌面端：IAPF 结果投影、静态/动态窗口诊断模型和 IAPF 详情视图；所有 EEG 数学与拟合继续由后端执行。
- 科学契约：IAPF 数值口径改变，必须提升科学版本和实现身份，使旧缓存不复用；时间、单位、预处理、Welch 和共享质量门保持不变；IAPF 输入升级为后枕 ROI，默认动态策略为 30 s / 5 s。
- 兼容与迁移：当前版本客户端只读取当前结果格式；部署需重启后端和桌面端。数据库无需迁移，既有 Run 与历史结果不重写。回滚为恢复上一应用版本；不得将新拟合结果解释为旧版本结果。
- 非目标：采集页新增拟合面板、改变采集趋势 8–13 Hz 显示轴或后端 7–13 Hz 搜索范围、改变共享预处理/质量门、临床效度声明。
