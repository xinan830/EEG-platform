# Proposal

## Why

阶段 0 要把 Windows x64、Python 3.12.0 的科学计算依赖变成可复建、可核查的基线，同时保留项目声明的 Python 3.10–3.12 支持。当前锁文件含有 specparam 预发布版本，且 YASA 冻结模型由旧版 scikit-learn 序列化，升级需要明确兼容边界。

## What Changes

- 逐依赖组核查 NumPy、SciPy、MNE、scikit-learn、AntroPy、mne-icalabel 等依赖的稳定版、Python 范围、Windows wheel 与打包兼容性。
- 更新经过验证的锁定版本，保留 Python 3.10–3.12 的解析覆盖；不迁移解释器。
- 对当前无稳定替代的预发布依赖及其运行时模型兼容限制留下证据，不做未经验证的强制升级。

## Capabilities

### New Capabilities
- `scientific-runtime-baseline`: 可复现且支持声明 Python 版本范围的科学计算依赖基线。

### Modified Capabilities

## Impact

影响 `backend/pyproject.toml`、`backend/uv.lock`、Windows 冻结打包与阶段 0 验收记录；不改变 API、EEG 时间/单位/通道语义或科学算法定义。
