# Proposal

## Why

阶段 1 审计发现，当前 ICLabel/ICA 已具备 ONNX 分类、Brain/Other 保护规则、收敛门控与 `ica_fit_fingerprint` 模型缓存，但在“模型建议—人工确认—持久化追溯—拒绝全部建议”的闭环上仍存在可确认缺口：用户的最终成分选择只保存在桌面端内存视图状态中，没有与 `ica_fit_fingerprint` 一起持久化到后端审计文件；弹窗缺少一键拒绝全部推荐（“全部保留”）以及应用前逐成分理由汇总与 Brain 误选提示。

## What Changes

- 在后端 `IcaReviewCache` 中为已缓存的 `ica_fit_fingerprint` 增加独立的审查决策持久化（`<fingerprint>.decision.json`），明确分离 `recommended_exclude_components`（模型建议）与 `user_excluded_components`（用户最终选择），记录分类器版本、权重哈希、规则版本、各成分 7 类概率与拟合参数。
- 新增 `POST /api/recordings/{recording_id}/preprocessing/ica-review-decision` 与 `GET /api/recordings/{recording_id}/preprocessing/ica-review-decision` 接口；当指纹不存在或已失效时返回 `409 ICA_REVIEW_FINGERPRINT_STALE`，并在重开 `ica-components` 审查时回传匹配的 `saved_decision`。
- 在桌面端 `IcaReviewDialog` 中新增“全部保留”按钮、明确区分“系统推荐 vs 用户当前选择”、展示待剔除成分分类标签与概率理由，并在用户手动勾选 `Brain` 成分时给出警示。

## Capabilities

### New Capabilities
- `preprocessing/iclabel-review-loop`: 显式区分模型建议与用户最终选择的 ICA 审查确认、持久化追溯与过时指纹失效门控。

### Modified Capabilities

## Impact

影响 `backend/app/services/preprocessing/ica_review_cache.py`、`artifact_inspection.py`、`backend/app/models/preprocessing_preview.py`、`backend/app/api/preprocessing.py` 以及桌面端 `IcaReviewDialog`、`ReviewPreprocessingViewModel` 与 `PreprocessingContracts`。不修改 ICLabel 分类公式、不静默删除任何成分。
