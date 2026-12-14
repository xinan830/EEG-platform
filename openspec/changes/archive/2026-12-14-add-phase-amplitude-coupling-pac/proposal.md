# Proposal

## Why

科研分析路线图阶段 4 要求交付基于 Tort Modulation Index（18 相位箱）的静态相位—幅值耦合（PAC）分析能力，严格在连续清洁片段内分别滤波与 Hilbert 变换、保留片段内循环移位 surrogate 显著性检验及 BH-FDR 多重比较校正，并将效应量（MI）与统计显著性（p/q）分开呈现，不在坏段两侧拼接或展示未经检验的“显著耦合热图”。

## What Changes

- 新增纯科学引擎 `backend/app/scientific/primitives/pac.py`（`pac-tort-mi-v2`），实现 Tort MI（18 相位箱）、零相位 Butterworth SOS 带通滤波、连续清洁片段边缘裁剪（2 个相位周期）、频带重叠与 Nyquist 门控、片段内循环移位 surrogate（`min_shift_s = max(1/f_p, 0.5)`）与同分析族 BH-FDR `q` 值校正。
- 新增 `backend/app/models/pac.py`、`backend/app/services/analysis/pac_service.py`、`backend/app/api/pac.py`（`POST /api/recordings/{recording_id}/pac/analyze`）并接入 `backend/app/main.py`，记录完整 provenance（频带、滤波参数、surrogate 数、随机种子、移位约束、多重比较族大小与 FDR 方法）。
- 在 WPF Review 新增独立停靠面板 `review.pac`（`PAC 相位耦合`），独立展示原始 MI 耦合热图、可选 BH-FDR `q < 0.05` 显著性叠加、18 相位箱分布柱状图、单格详情与 CSV 导出。

## Capabilities

### New Capabilities
- `analysis/phase-amplitude-coupling`: 静态 Tort MI 相位—幅值耦合计算、循环移位 surrogate 显著性检验、BH-FDR 校正与 WPF 交互面板。

### Modified Capabilities

## Impact

新增 PAC OpenSpec、科学引擎、后端服务/API 及 WPF Review 独立面板；首版仅覆盖静态 comodulogram，不改变既有任何分析算法或持久化数据；动态 PAC 另行立项。
