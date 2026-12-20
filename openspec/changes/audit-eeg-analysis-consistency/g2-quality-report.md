# G2 验收报告｜EEG 信号质量评估中心

> 本文为前期实施记录。当前数值、阻断及验收范围以[整改复验](remediation-verification.md)为准。

```text
阶段 / 任务号 / 提交号或工作区范围：Phase 2 / Tasks 2.1–2.5 / 工作区未提交（基于 c2975ff98f4b416800f02fc3ffe9b791ad93d05a）
变更入口 / 已知影响 / 回退方式：
  - backend/app/scientific/primitives/signal_quality_dictionary.py（指标字典与阈值常量）
  - backend/app/scientific/primitives/signal_quality.py（纯科学计算原语）
  - backend/app/models/signal_quality.py、backend/app/services/analysis/signal_quality_service.py、backend/app/api/signal_quality.py
  - backend/app/research_workflow_wiring.py（由 main.py 调用）
  - desktop-client/.../SignalQualityContracts.cs、HttpAlgorithmClient.SignalQuality.cs、SignalQualityFeatureGate.cs、SignalQualityCenterViewModel.cs、SignalQualityCenterWindow.xaml(.cs)
  - 回退方式：关闭 SignalQualityFeatureGate.IsSignalQualityCenterEnabled 即可仅停用质量中心页，不影响既有回溯与分析算法。
样本匿名键 / 参考 / 通道 / 窗口 / 预处理 / 算法参数：
  - 合成基准：fs=500 Hz，10 s 窗（4 s/2 s Hann Welch）
  - 真实录音 DS1（source_sha256 前缀 d52b02b23d89，匿名键 rec_c8f1820aea3a，1000 Hz，19 导，[10, 30) s）
  - 真实录音 DS2（source_sha256 前缀 58bf3309e699，匿名键 rec_9e772b7b63b1，500 Hz，19 导，[10, 30) s）
  - 处理后对照参数：1–40 Hz 带通 + 50 Hz 陷波（contiguous_clean_segments）
```

| 场景 | 预期 | 实际 | 独立基准 | 误差及容差 | 状态 | 证据位置 |
|---|---|---|---|---|---|---|
| 50 Hz 正弦 + 白噪 | 工频比与独立 Welch 一致 | 37.48316 dB | 37.48316 dB | 0.0 dB (≤ 1e-9) | PASS | g2_quality_results.json |
| 40 Hz 低通截断 | 处理后工频为 null + 原因 | `None` / `LOWPASS_TRUNCATES_LINE_BAND` | 不可用 | N/A | PASS | g2_quality_results.json |
| 重叠拒收 `[1,4)` + `[3,5)` / 10 s | 并集去重，有效 6.0 s / 60% | 6.0 s / 0.60 | 6.0 s / 0.60 | 0.0 | PASS | g2_quality_results.json |
| 平直信号 | `flatline_ratio=1.0` | 1.0，全部窗口标记 `flatline` | 1.0 | 0.0 | PASS | g2_quality_results.json |
| 尖峰异常 (>150 µV) | 触发 `ptp_anomaly` | `max_ptp=300.0 uV`，窗口标记 | 300.0 uV | 0.0 | PASS | g2_quality_results.json |
| NaN 缺失段 (10%) | `missing_samples=500` | 500 点，`missing_ratio=0.1` | 500 点 | 0.0 | PASS | g2_quality_results.json |
| 正常对照 | 0 缺失，0 平直 | 0 缺失，0 平直 | 0 | 0.0 | PASS | g2_quality_results.json |
| 疑似桥接提示 | `advisory_only=True`，不自动剔除 | Fp1/Fp2 提示，`advisory_only=True` | 仅提示 | N/A | PASS | g2_quality_results.json |
| DS1 真实 EDF 质量评估 | 19 导，导出无路径泄露，原 EDF 未变 | raw=39.1998 dB，proc=`LOWPASS_TRUNCATES_LINE_BAND`，common=20000，原哈希不变 | N/A | N/A | PASS | g2_quality_results.json |
| DS2 真实 EDF 质量评估 | 19 导，导出无路径泄露，原 EDF 未变 | raw=11.756 dB，proc=`LOWPASS_TRUNCATES_LINE_BAND`，common=10000，原哈希不变 | N/A | N/A | PASS | g2_quality_results.json |
| WPF 质量页交互回跳 | 点击异常格回跳波形绝对时间 | 代码已接通 `SeekRequested -> ViewModel.SeekAsync`；真实桌面目视点击待验收 | — | — | BLOCKED | SignalQualityCenterWindow.xaml.cs |

```text
手动操作、命令与环境 / 未执行项及原因：
  - Python 3.12.0 (backend/.venv), NumPy 2.5.5, SciPy 1.18.1
  - 命令：backend/.venv/Scripts/python.exe scratch/g2_quality_verify.py（exit 0）
  - 未执行项：WPF 质量中心窗口真实桌面点击回跳待用户验收。
需要复核的结论：
  - 50 Hz 陷波、坏段拒收与插值仅在“处理后对照”列展示，原始采集质量始终基于未陷波/未带通信号。
  - 无综合好坏分、无自动坏道/坏段剔除。
```
