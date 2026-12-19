# G1 阶段验收报告（Phase 1：统一分析联动地基）

验收日期：2026-12-18\
OpenSpec 变更：`unify-eeg-analysis-and-comparison`（阶段一：`1.1–3.3`）

## 一、环境与版本

- **运行环境**：Windows 11 x64，Python 3.12.0（`backend/.venv`），.NET 10 Release（`BrainPlatform.Desktop`）
- **新增独立测试脚本数**：**0**（全部参数化案例追加至现有套件）
- **未修改范围**：后端逆解算法内核、头模网格、MRI 联动、50 Hz 陷波策略、ICA 人工审核门禁均未改动

## 二、自动化定向测试结果

1. **后端定向 pytest**（`test_source_localization_bands.py` + `test_source_localization_core.py` + `test_source_localization_gate.py`）
   - 结果：**21/21 通过**
   - 覆盖：`effective_evidence` v1 契约、`input_digest` 对 `request_id` 不变性、窄带频段预设与边界、P1/P2 边缘保护及 4 格 ICA 合成验证。
2. **WPF Release 定向测试**（`ReviewAnalysisBinding` / `ReviewAnalysisCoordinator` / `SourceLocalization`）
   - 结果：**13/13 通过**（`BrainPlatform.Desktop` 编译零警告零错误）
   - 覆盖：12 面板能力矩阵、PSD `[10000, 30000)` 样本（1000 Hz → `[10, 30) s`）+ Alpha `8–13 Hz` → 3D 源定位、`O1` 单导观察焦点不作单导反演、10.2 Hz 候选峰无边界阻断与补充边界生效、`<4 s / >60 s` 窗口阻断不偷换、Specparam/PAC/1b/1c 保留独立约束与不跳回 `Fp1`、解除频段保留锁定时间、来源关闭冻结、防循环重入守卫、会话重置与 RMS/Mean/帧切换零重算。
3. **工程门禁**
   - `backend/scripts/check_file_sizes.py`：通过（所有修改/新增业务文件均 `<= 400` 行）
   - `git diff --check`：通过
   - `openspec validate unify-eeg-analysis-and-comparison --strict --no-interactive`：通过

## 三、真实授权 EDF 四格核对（Task 3.1，摘要扩充前的历史记录）

- **脱敏样本标识**：SHA-256 前缀 `d52b02b23d89`，采样率 `1000.0 Hz`，总通道数 `28`，总时长 `150.0 s`
- **分析条件**：窗口 `[10.0, 30.0) s`，频段 `Alpha (8–13 Hz)`，陷波 `50 Hz`，汇总模式 `rms`
- **无人工确认 ICA 拒绝校验**：返回 `HTTP 409`（`ICA_REVIEW_MODEL_EXPIRED`）

| 格号 | 参考 | 坏段剔除 (`reject`) | 有效通道数 | 有效清洁时长 (s) | `input_digest` 前 12 位 | RMS 峰值 | 联动 vs 独立最大绝对差 |
| --- | --- | --- | ---: | ---: | --- | ---: | ---: |
| 1 | `REF` | 关 (`none`) | 19 | 20.000 | `f7f7d316f215` | 26.5276 | 0.0 |
| 2 | `REF` | 开 (`reject`) | 19 | 18.417 | `ef1bcca366bb` | 26.3881 | 0.0 |
| 3 | `AVG` | 关 (`none`) | 19 | 20.000 | `c89fc16df364` | 26.5276 | 0.0 |
| 4 | `AVG` | 开 (`reject`) | 19 | 20.000 | `0b407f382146` | 26.5276 | 0.0 |

## 四、未验证项与边界说明

- 本轮未在真实 WPF 桌面窗口中执行人工点击/目视交互走查（包括弹窗外观、持续跟随视觉刷新与悬浮联动条实机点击）；
- 真实 EDF 校验仅覆盖未确认 ICA 的 409 拒绝路径，未对该样本做人工 ICA 成分审核后应用。
- 阶段二同录音对比已实施，跨录音限制见 G2 报告。

## 补充回归

协调器层：12 个来源 × 11 个不同目标 × REF/AVG × none/reject，共 528 组模拟快照，检查阻断、窗锁定、关闭冻结与重置。该数量不是实际 HTTP 请求数，也不是 GUI 操作次数。

真实 EDF 服务层：[10,70) s 四格分别执行动态连接、CAP、Gaussian-HMM、微状态、熵、PAC，24 次中 23 次有有效窗。REF + reject 动态连接仅 3 个有效窗，无法分为 4 状态；另取 [10,130) s 成功，原场景仍记阻断。PAC 限 O1，相位频点 5、6 Hz，振幅频点 30、35 Hz。O1 的 STFT 四格各 57 窗。其余五项见 G2 表。未覆盖所有通道与频带的笛卡尔积。

发现并修正部分接口在切换坏段策略后输入摘要不变的问题。新版绑定导联、预处理和请求参数，排除 request_id。真实 REF 下 none/reject 摘要前缀：熵 774687a9 / 1f9a97f3，PAC 037350a6 / 6ffc17b3。上表旧摘要不可用于新版缓存。WPF 复用要求目标摘要匹配，切会话清理旧结果，保留角色冲突原因。

联动保留未编辑的样本窗和频段边界。30–50 Hz Gamma 不直接传给上限 45 Hz 的源定位，30–40 Hz Low Gamma 不扩展成标准网络 Gamma。8.02–13 Hz 保持自定义频带。已完成窗优先用于快照，拒绝直接冻结无结果的游标估计窗。以上边界及换侧失效纳入 WPF 定向验证，逐面板播放联动仍需实机走查。
