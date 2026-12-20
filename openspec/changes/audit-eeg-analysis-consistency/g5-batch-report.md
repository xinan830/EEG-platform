# G5 验收报告｜批量分析配方与科研报告

> 本文为前期实施记录。当前数值、阻断及验收范围以[整改复验](remediation-verification.md)为准。

```text
阶段 / 任务号 / 提交号或工作区范围：Phase 5 / Tasks 5.1–5.4 / 工作区未提交（基于 c2975ff98f4b416800f02fc3ffe9b791ad93d05a）
变更入口 / 已知影响 / 回退方式：
  - backend/app/models/research_batch.py（research-recipe-v1）
  - backend/app/services/analysis/research_batch_service.py（去重、限并发、取消、重试、staging->os.replace 原子发布）
  - backend/app/services/analysis/scientific_report_builder.py（匿名长表/宽表/列字典/JSON 侧车/HTML/MD 报告 + 零泄露校验）
  - backend/app/api/research_batch.py（挂载 /api/batch-runs/research）
  - 回退方式：停用 /api/batch-runs/research，保留已有报告快照与单跑分析。
样本匿名键 / 参考 / 通道 / 窗口 / 预处理 / 算法参数：
  - DS1（1000 Hz，19 导，[10,20) s 及 50 项滑窗夹具复用）
  - 配方：psd / rbp / signal_quality，Alpha 8–13 Hz，1–40 Hz 带通 + 50 Hz 陷波
```

| 场景 | 预期 | 实际 | 独立基准 | 误差及容差 | 状态 | 证据位置 |
|---|---|---|---|---|---|---|
| 混合批处理（正常+重复+缺录音） | 去重 3，状态总数守恒 6=3+3 | `total=9, dedup=3, unique=6, succeeded=3, failed=3` | 6 | 0 | PASS | g5_batch_results.json |
| 原子发布（无残缺暂存） | 0 个 `.staging` 残留 | 0 | 0 | 0 | PASS | g5_batch_results.json |
| 缺失人工 ICA | 仅阻断依赖项，不自动确认 | `blocked=1` | `blocked=1` | 0 | PASS | g5_batch_results.json |
| 取消排队批次 | `cancelled=1` | `cancelled=1` | 1 | 0 | PASS | g5_batch_results.json |
| 50 项调度压测（夹具复用） | 50/50 完成，显式标注非 50 人 | `unique=50, succeeded=50, failed=0` | 50 | 0 | PASS | g5_batch_results.json |
| 图表/数值反查与隐私零泄露 | 3 条反查链，0 路径/文件名泄露 | `back_ref_samples=[row_1,row_2,row_3], privacy_leak_count=0` | 0 泄露 | 0 | PASS | g5_batch_results.json |

```text
手动操作、命令与环境 / 未执行项及原因：
  - Python 3.12.0 (backend/.venv), ThreadPoolExecutor(max_workers=4)
  - 命令：backend/.venv/Scripts/python.exe scratch/g5_batch_verify.py（exit 0，11s）
  - 说明：50 项压测明确标注为 DS1 滑窗夹具复用，绝不冒充 50 名受试者。
需要复核的结论：
  - 长表/宽表缺失值留空不补零；报告附显式非诊断/非疗效声明。
```
