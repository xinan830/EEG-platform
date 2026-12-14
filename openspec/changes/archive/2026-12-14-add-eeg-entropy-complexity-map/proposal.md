# Proposal

## Why

科研分析路线图阶段 2 要求交付独立的 EEG 熵值与复杂度地图，首发仅交付归一化排列熵（Permutation Entropy）与归一化频谱熵（Spectral Entropy），不生成混合“复杂度总分”，并且显式声明直接依赖 `antropy>=0.2.3`。

## What Changes

- 在 `backend/pyproject.toml` 显式声明直接依赖 `antropy>=0.2.3` 并保持 `uv.lock` 一致。
- 新增纯科学引擎 `backend/app/scientific/primitives/entropy_map.py`（`entropy-complexity-v2-channel-quality`），严格以 10 秒窗、5 秒步长滑窗（坏段切断窗口、不填零不拼接、至少 3 个有效窗），分别计算归一化排列熵（`order=3, delay=1`，除以 $\log_2(3!)$）与归一化频谱熵（1–40 Hz Welch PSD 的 Shannon entropy 除以 $\log_2(\text{bin\_count})$），并构建仅包含已确认皮层 EEG 通道的 2D 地形图。
- 新增 `EntropyService`、`POST /api/recordings/{recording_id}/entropy/analyze` 接口与完整 provenance 留痕。
- 在 WPF Review 新增独立停靠面板 `review.entropy`（`熵值复杂度地图`），支持排列熵/频谱熵地形图切换、通道联动、每通道中位数/四分位距表格、CSV 导出及非临床边界提示。

## Capabilities

### New Capabilities
- `analysis/eeg-entropy-complexity-map`: 归一化排列熵与归一化频谱熵的后端科学计算、皮层地形图与 Review 独立面板。

### Modified Capabilities

## Impact

影响 `backend/pyproject.toml`、`backend/uv.lock`、`backend/app/scientific/primitives/entropy_map.py`、`backend/app/models/entropy.py`、`backend/app/services/analysis/entropy_service.py`、`backend/app/api/entropy.py`、`backend/app/main.py` 及 WPF Review 模块；不改变既有频谱/RBP/Specparam 算法或持久化数据。
