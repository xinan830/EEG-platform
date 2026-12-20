# G3 验收报告｜同人跨录音与多时间段统计

> 本文为前期实施记录。当前数值、阻断及验收范围以[整改复验](remediation-verification.md)为准。

```text
阶段 / 任务号 / 提交号或工作区范围：Phase 3 / Tasks 3.1–3.5 / 工作区未提交（基于 c2975ff98f4b416800f02fc3ffe9b791ad93d05a）
变更入口 / 已知影响 / 回退方式：
  - backend/app/scientific/primitives/multi_window_stats.py（等权多窗统计与配对/条件差值原语）
  - backend/app/models/comparison_multi.py、backend/app/services/analysis/comparison_multi_service.py、backend/app/api/comparisons_multi.py
  - backend/app/research_workflow_wiring.py（生产默认 allow_cross_recording=False）
  - desktop-client/.../ComparisonMultiContracts.cs、HttpAlgorithmClient.ComparisonsMulti.cs、ComparisonWorkbenchViewModel.MultiWindow.cs、ComparisonWorkbenchWindow.xaml(.cs)
  - 回退方式：生产端跨录音门禁默认关闭（409 PAIR_VALIDATION_PENDING），保留同录音分析。
样本匿名键 / 参考 / 通道 / 窗口 / 预处理 / 算法参数：
  - 真实录音 DS1（rec_c8f1820aea3a，1000 Hz，19 导 REF，[10,20)/[20,30)/[22,32)/[35,45)/[45,55) s）
  - 真实录音 DS2（rec_9e772b7b63b1，500 Hz，19 导 REF）
  - 1–40 Hz 带通 + 50 Hz 陷波，Alpha 8–13 Hz，wPLI
  - 本地数据库 paired_subjects = 0（两份 EDF 非同一受试者，禁止冒充配对）
```

| 场景 | 预期 | 实际 | 独立基准 | 误差及容差 | 状态 | 证据位置 |
|---|---|---|---|---|---|---|
| 手算 `[1,3,5]` + 1 无效窗 | n=3, excl=1, 均值=3, 中位=3, 样本 SD=2 | 3.0 / 3.0 / 2.0 | 3.0 / 3.0 / 2.0 | 0.0 | PASS | g3_comparison_results.json |
| 单有效窗标准差 | `None` | `None` | `None` | 0.0 | PASS | g3_comparison_results.json |
| 重叠窗阻断扩大样本量 | `OVERLAPPING_WINDOWS_TREND_ONLY` | blocked | blocked | N/A | PASS | g3_comparison_results.json |
| 状态编号直接相减 | `STATE_LABEL_SUBTRACTION_FORBIDDEN` | blocked | blocked | N/A | PASS | g3_comparison_results.json |
| 配对窗缺显式 `pair_key` | `EXPLICIT_PAIR_KEYS_REQUIRED` | blocked | blocked | N/A | PASS | g3_comparison_results.json |
| RBP 20%→25% 单位 | +5 pp | +5.0 pp | +5.0 pp | 0.0 | PASS | g3_comparison_results.json |
| 生产端跨录音请求 | 409 `PAIR_VALIDATION_PENDING` | 409 | 409 | N/A | PASS | g3_comparison_results.json |
| 同录音多窗 A=A 零差 | `abs(delta) <= 1e-9` | 0.0 | 0.0 | 0.0 | PASS | g3_comparison_results.json |
| 同录音多窗交换反号 | `max_err <= 1e-9` | 0.0 | 0.0 | 0.0 | PASS | g3_comparison_results.json |
| 隔离跨录音：身份冲突 | `SUBJECT_IDENTITY_CONFLICT` | blocked | blocked | N/A | PASS | g3_comparison_results.json |
| 隔离跨录音：异采样率(1000 vs 500 Hz) | 阻断且不自动重采样 | `HETEROGENEOUS_SAMPLING_RATE` | blocked | N/A | PASS | g3_comparison_results.json |
| 身份更正留痕升版 | `identity_version` 递增 | version 1 -> 2 | version 2 | 0 | PASS | g3_comparison_results.json |
| 真实同人配对录音验收（含原变更 6.2） | 两份已确认同人录音 | 本地 `paired_subjects=0` | — | — | BLOCKED | storage/brain-platform-v2.sqlite3 |

```text
手动操作、命令与环境 / 未执行项及原因：
  - Python 3.12.0 (backend/.venv), NumPy 2.5.5, SciPy 1.18.1
  - 命令：backend/.venv/Scripts/python.exe scratch/g3_comparison_verify.py（exit 0）
  - 阻断项：本地无已确认同人双录音，真实跨录音验收（3.5 / 原变更 6.2）保持 BLOCKED，生产门禁双重关闭。
需要复核的结论：
  - 多窗等权统计与同录音多窗验证通过；真实跨录音待补齐配对数据后放行。
```
