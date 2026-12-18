# 分频段 3D 源定位整体验收报告 (`verify-band-source-localization`)

## 一、总判定与未闭合边界

### 独立复核修订

最终复跑为 14 PASS、0 FAIL、14 BLOCKED，退出码 2，EDF 前后摘要相同。14 个可用场景均核对了 RMS、Mean 及所有有效帧的峰值、半球内索引与 fsaverage 顶点毫米坐标。独立汇总最大绝对误差分别为 9.537e-7、4.769e-7 以内，帧网格最大时间差 0 s。A01/A03 的 RMS 数组差为 0，峰值均为 LH #6872，约 15.007。另用合成 EDF 验证跨临时库恢复已保存的模型和决策。定向回归覆盖后端 31 项、WPF Release 59 项和 Node 23 项，均通过。

- 原试跑将随机导入 ID 纳入 ICA 拟合指纹。下方历史表内的指纹与耗时仅描述当时运行，禁止按旧指纹重命名人工记录。复核用存档 EDF 文件名去掉扩展名作为原录音 ID，若文件改名则用 `--recording-id` 指定原目录登记 ID。录音内容、导联、成分选择及有效拟合参数均须匹配。
- 默认读取 EDF 同级的 `.ica-review-models`。使用 `--ica-decision-dir` 可指定审查根目录或录音子目录。配套的 `.decision.json`、`.meta.json` 和 `-ica.fif` 必须同时有效。只在隔离库中重放，保留确认时间和完整 SHA-256。禁止用临时重新拟合的模型代替已审查模型。
- 完整运行退出码 2 表示仍有阻塞，1 表示失败。未执行的专项检查不再报告成功。自动验收不会代替实机签核。
- 截图中 PSD 为 29–39 s 的 Alpha 平均功率谱密度，3D 为 20 s 窗口内 39.38 s 的瞬时帧。两者无法直接对照。复查应把 3D 窗口设为 10 s，核对实际起止秒并选择 RMS。PSD 的单通道状态与地形图状态分别展示，REF/AVG 切换仅在电极唯一匹配时映射。

- **总判定**：**`BLOCKED`**（**14 PASS / 0 FAIL / 14 BLOCKED**）
- **阻塞原因**：
  1. 真实录音 `44657d6655344a08933355b654a2dd63.edf` 在本地无人工确认的 ICA 审查决策文件（`.decision.json`），按规范禁止自动确认，因此全部 14 个 `prep=ON` 场景均标为 `BLOCKED`（`ICA_HUMAN_REVIEW_DECISION_MISSING`）。
  2. 桌面端自动化回归已全部通过，但 **任务 4.2、4.3**（真实 WPF 窗口目视交互与脱敏截图）仍待人工实机操作，**任务 5.3** 待独立复核；本变更**暂不归档**。
  3. 原变更 `build-template-eeg-source-localization` 的发布与显示升级前置项（`1.3` 第三方数据再分发审核、`2.4` 完整冻结包构建、`5.6` ico-6 显示升级收口、`6.3` 冻结包断网端到端验收）仍保持独立未开放状态。

---

## 二、基线与环境清单

| 项目 | 实测值 |
|---|---|
| Git HEAD | `a4c3ff29102cf4aa6d957b84effda362266935db` |
| 运行环境 | `Windows-11-10.0.26300-SP0` · `Python 3.12.0` · `MNE 1.13.2` |
| `backend/uv.lock` SHA-256 | `c4375bd2b991ef37ea1630337109590873e064faff60fbcd1d1360c0613c7acf` |
| 源模型清单 `manifest.json` SHA-256 | `dd59511e2ce07aeff106da7c7698c85d4f9a87d0f899de62f16a13178e00cca9` |
| 科学验证报告 `validation_report.json` SHA-256 | `45e81ca394b552e187810ce6fbf20c03456e6c5a8cc7912ddbd30bdb24e12ed9` |
| 只读真实 EDF 文件 | `storage/recordings/44657d6655344a08933355b654a2dd63.edf` |
| EDF SHA-256（运行前后完全一致） | `d52b02b23d89c843bd68ef037f3dd037121909ab15604cbb34c14b92d868bc69` |
| 录音采样率与通道 | `1000.0 Hz`，原始 `28` 导；保留 `19` 导标准皮层通道（`Fp1..O2`），排除 `M1, M2, CH0021, CH0023..CH0028` 共 `9` 导 |
| 非冻结开发模式门禁 | `available=True`, `license_verified=False`, `code="SOURCE_MODEL_READY"`（冻结模式受 `SOURCE_MODEL_LICENSE_REVIEW_REQUIRED` 拦截） |
| 固定分析参数 | `[10.0, 30.0) s` · 目标 `250.0 Hz` · `SNR=3.0` · `12` 帧 · `50.0 Hz` 陷波 · `summary_mode="rms"` |

---

## 三、可复跑命令

```powershell
# 1. 后端契约、分频段、采样、API 与核心测试（36/36 通过）
backend\.venv\Scripts\python.exe -m pytest backend/tests/test_band_source_verification.py backend/tests/test_source_localization_bands.py backend/tests/test_source_localization_sampling.py backend/tests/test_source_localization_api.py backend/tests/test_source_localization_core.py -q

# 2. 28 场景真实 EDF 矩阵 + 独立数值/等价/帧数/缓存/取消/ICA负向检查
backend\.venv\Scripts\python.exe backend/scripts/verify_band_source_localization.py --scenarios all --with-checks --output-dir <local_output_dir>

# 3. 若已完成人工 ICA 审查，补充 --ica-decision-dir 复跑全部 28 场景
backend\.venv\Scripts\python.exe backend/scripts/verify_band_source_localization.py --scenarios all --with-checks --ica-decision-dir <human_ica_decisions_dir> --output-dir <local_output_dir>

# 4. WPF Release 定向测试 & Node 3D/MRI 视图测试
dotnet test desktop-client/BrainPlatform.Desktop.Tests/BrainPlatform.Desktop.Tests.csproj -c Release --filter "FullyQualifiedName~SourceLocalization|FullyQualifiedName~SourceCortexCanvas|FullyQualifiedName~IcaConfirmation"
node --test desktop-client/scripts/test_source_mri_bridge.mjs desktop-client/scripts/test_source_display_mapping.mjs

# 5. 工程规模与规范检查
backend\.venv\Scripts\python.exe backend/scripts/check_file_sizes.py
git diff --check
openspec validate verify-band-source-localization --strict --no-interactive
```

---

## 四、28 场景真实 EDF 验证结果 (`B01`–`C04`)

- 所有 14 个 `PASS` 场景：`clean_sample_ratio = 1.0`、`effective_sample_ratio = 1.0`、`effective_clean_duration_s = 20.0 s`、`summary_sample_count = 5000`、`max_frame_grid_err_s = 0.0 s`、`effective_solver_reference = "average_reference_projection"`。
- 独立 `float64` 重算对照容差：`rtol=1e-5, atol=1e-5`（实测全部 `≤ 9.536e-7`）。

| 场景 ID | 频段 (Hz) | 参考 | 预处理 | 状态 | RMS 峰值 (顶点 / 分数) | Mean 峰值 (顶点 / 分数) | 独立误差 (RMS / Mean) | 首次 / 缓存耗时 (ms) | 说明 / 阻塞原因 |
|---|---|---|---|---|---|---|---:|---:|---|
| B01 | 宽带 1–40 | REF | 关 | PASS | RH #2194 / 20.898 | RH #9435 / 16.141 | 9.53e-7 / 4.77e-7 | 12063.0 / 407.4 | — |
| B02 | 宽带 1–40 | REF | 开 | BLOCKED | — | — | — | — | 缺人工 ICA 决策 (`c8bde3fd73e60f448eb31e87`) |
| B03 | 宽带 1–40 | AVG | 关 | PASS | RH #2194 / 20.898 | RH #9435 / 16.141 | 9.53e-7 / 4.77e-7 | 5849.5 / 416.2 | — |
| B04 | 宽带 1–40 | AVG | 开 | BLOCKED | — | — | — | — | 缺人工 ICA 决策 (`bdc976834000240dce4230d3`) |
| D01 | Delta 1–4 | REF | 关 | PASS | RH #2194 / 19.938 | LH #4834 / 15.020 | 9.54e-7 / 4.77e-7 | 5314.2 / 379.5 | — |
| D02 | Delta 1–4 | REF | 开 | BLOCKED | — | — | — | — | 缺人工 ICA 决策 (`c8bde3fd73e60f448eb31e87`) |
| D03 | Delta 1–4 | AVG | 关 | PASS | RH #2194 / 19.938 | LH #4834 / 15.020 | 9.53e-7 / 4.77e-7 | 5394.5 / 434.5 | — |
| D04 | Delta 1–4 | AVG | 开 | BLOCKED | — | — | — | — | 缺人工 ICA 决策 (`bdc976834000240dce4230d3`) |
| T01 | Theta 4–8 | REF | 关 | PASS | RH #7145 / 4.763 | RH #5086 / 3.890 | 2.38e-7 / 1.19e-7 | 5020.1 / 365.9 | — |
| T02 | Theta 4–8 | REF | 开 | BLOCKED | — | — | — | — | 缺人工 ICA 决策 (`c8bde3fd73e60f448eb31e87`) |
| T03 | Theta 4–8 | AVG | 关 | PASS | RH #7145 / 4.763 | RH #5086 / 3.890 | 2.38e-7 / 1.19e-7 | 5049.9 / 345.8 | — |
| T04 | Theta 4–8 | AVG | 开 | BLOCKED | — | — | — | — | 缺人工 ICA 决策 (`bdc976834000240dce4230d3`) |
| A01 | Alpha 8–13 | REF | 关 | PASS | LH #6872 / 15.007 | LH #6872 / 11.839 | 4.77e-7 / 4.77e-7 | 4370.6 / 383.7 | — |
| A02 | Alpha 8–13 | REF | 开 | BLOCKED | — | — | — | — | 缺人工 ICA 决策 (`c8bde3fd73e60f448eb31e87`) |
| A03 | Alpha 8–13 | AVG | 关 | PASS | LH #6872 / 15.007 | LH #6872 / 11.839 | 4.77e-7 / 4.77e-7 | 4522.3 / 341.8 | — |
| A04 | Alpha 8–13 | AVG | 开 | BLOCKED | — | — | — | — | 缺人工 ICA 决策 (`bdc976834000240dce4230d3`) |
| E01 | Beta 13–30 | REF | 关 | PASS | LH #6872 / 7.695 | LH #2291 / 6.231 | 2.38e-7 / 2.38e-7 | 5023.1 / 399.0 | — |
| E02 | Beta 13–30 | REF | 开 | BLOCKED | — | — | — | — | 缺人工 ICA 决策 (`c8bde3fd73e60f448eb31e87`) |
| E03 | Beta 13–30 | AVG | 关 | PASS | LH #6872 / 7.695 | LH #2291 / 6.231 | 2.38e-7 / 2.38e-7 | 4824.3 / 362.1 | — |
| E04 | Beta 13–30 | AVG | 开 | BLOCKED | — | — | — | — | 缺人工 ICA 决策 (`bdc976834000240dce4230d3`) |
| G01 | Low Gamma 30–40 | REF | 关 | PASS | RH #3951 / 3.408 | RH #3951 / 2.756 | 1.19e-7 / 1.19e-7 | 4753.7 / 380.5 | — |
| G02 | Low Gamma 30–40 | REF | 开 | BLOCKED | — | — | — | — | 缺人工 ICA 决策 (`c8bde3fd73e60f448eb31e87`) |
| G03 | Low Gamma 30–40 | AVG | 关 | PASS | RH #3951 / 3.408 | RH #3951 / 2.756 | 1.19e-7 / 1.19e-7 | 4961.2 / 368.7 | — |
| G04 | Low Gamma 30–40 | AVG | 开 | BLOCKED | — | — | — | — | 缺人工 ICA 决策 (`bdc976834000240dce4230d3`) |
| C01 | 自定义 9–12 | REF | 关 | PASS | LH #3776 / 12.672 | LH #3776 / 10.261 | 4.77e-7 / 4.77e-7 | 4891.3 / 380.5 | — |
| C02 | 自定义 9–12 | REF | 开 | BLOCKED | — | — | — | — | 缺人工 ICA 决策 (`c8bde3fd73e60f448eb31e87`) |
| C03 | 自定义 9–12 | AVG | 关 | PASS | LH #3776 / 12.672 | LH #3776 / 10.261 | 4.77e-7 / 4.77e-7 | 5662.1 / 402.4 | — |
| C04 | 自定义 9–12 | AVG | 开 | BLOCKED | — | — | — | — | 缺人工 ICA 决策 (`bdc976834000240dce4230d3`) |

---

## 五、专项对照、缓存、取消与性能证据

1. **7 频段 `REF` vs `AVG`（预处理关，有效掩码 SHA-256 均一致 `7bf918ed22ac03fc`）**：
   - `broadband`: `9.537e-07` · `delta`: `9.537e-07` · `theta`: `4.768e-07` · `alpha / beta / low_gamma / custom`: `0.0`（全部远低于 `≤ 1e-4`）。
2. **`A01` 展示帧数不变性（`1 / 5 / 12 / 25` 帧）**：
   - 与 `12` 帧相比，RMS 全皮层数组最大绝对误差均为 `0.0`（逐元素一致）。
3. **进程冷启动 vs 热算子首次求解 vs 缓存命中**：
   - 独立新进程冷启动 `A01`：`first_solve_ms = 11144.44 ms`，同进程缓存命中：`344.05 ms`（含本地 EDF 读取/预处理重入检查）。
   - 热算子缓存命中证明（`solve_template_sloreta` 调用计数器）：`A01` 首次 `41` 次分块求解 → 同输入复请求 **`0` 次求解调用**且 float32 解码逐元素相等；切至 `beta` / `AVG` / `[12, 32) s` 均触发 `41` 次求解；求解中途 `CancelledError` 取消后缓存残留 `0` 条。
4. **ICA 负向门禁**：
   - 真实数据仅证实未确认时返回 `ICA_REVIEW_REQUIRED`。旧记录的跨参考请求同样在未确认门禁停止，旧成分测试曾在临时库生成模拟确认，均不足以证明真实人工审查链路。两项改记 `BLOCKED_NO_REVIEW`。补齐决策后分别要求 `ICA_FIT_FINGERPRINT_MISMATCH` 和 `ICA_REVIEW_DECISION_MISMATCH`。

---

## 六、桌面端自动化与未验证项

- **已通过自动化验证**：
  - WPF `Release` 定向测试 **11/11 通过**（`SourceLocalization`、`SourceCortexCanvas`、`IcaConfirmation`，含 `RMS / Mean / 帧` 免后端重算切换与频段校验）。
  - Node 3D/MRI 视图测试 **23/23 通过**（`test_source_mri_bridge.mjs`、`test_source_display_mapping.mjs`，覆盖 `MNI305→MNI152` 仿射、体素边界拒绝、未配准本地 MRI 禁跳及恢复）。
- **尚未完成的人工实机项（`tasks.md` 中 `4.2`、`4.3`、`5.3` 保持未勾选）**：
  - 真实 WPF 窗口交互下目视核对 `A01`、`A04`、`C02`、坏段帧、`RMS/Mean/帧` 切换后的色条与峰值选点、MRI 十字线跳转与脱敏截图留档。

---

## 七、工程规模与规范检查

- **清理前 `check_file_sizes.py` 原始失败记录**：曾因工作区残留的 3 个未跟踪 `.codex-tmp` 临时构建目录中 5 个构建产物 JS（`connectome_layer.js`、`source_layer.js`、`tractography_layer.js`、`viewer.js`、`niivue.min.js`）未登记而失败。
- **清理 `.codex-tmp` 后复检**：`backend/scripts/check_file_sizes.py` 通过；`git diff --check` 退出码 `0`；`openspec validate verify-band-source-localization --strict --no-interactive` 通过。
