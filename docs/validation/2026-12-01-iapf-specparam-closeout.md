# IAPF specparam 升级与收口验证

日期：2026-12-01（Asia/Shanghai）。变更：`upgrade-iapf-specparam-diagnostics`；基于 `89483ad` 工作区完成，随本报告同次提交。结果为工程验证，不代表临床有效性或诊断准确率。

## 最终交付口径

- 保留 1–50 Hz 零相位与现有陷波、4 s Hann / 50% Welch；IAPF 默认完整 30 s / 5 s，显式 20 s 窗和 1/2 s 步长仍支持。Theta/Beta 与 BrainBeat 自身默认仍为 20 s / 1 s。
- 独立 IAPF 与个体化依赖共用后枕 ROI。virtualOz 在滤波后时域合成，再 Welch；ROI PSD 在线性域平均。存在公式时验证正输入角色与参考类型；同后缀不等于已证明完整参考公式一致。
- specparam 3–30 Hz fixed+Gaussian；7–13 Hz 搜索；R²>=0.8、MAE<=0.2 log10；峰高>=0.2 采用 Peak；CoG 同时要求最大 log10 超额>=0.05、正残差/背景和>=0.02。两项 CoG 门为本项目策略。
- 回顾/独立详情仅显示后端保存的双谱拟合与实际 ROI 徽章；采集保留趋势，默认采用值轨迹与 CoG 参考分轨。拒绝窗口可保留诊断曲线，但不产生有效趋势点。
- `GET /api/runs/{run_id}/iapf-fit` 为有类型只读接口，单窗最多 2048 cells，不读 EEG、不重拟合；首窗前不借未来数据。读取仍解析 Run JSON 和窗口边界，未宣称 O(1)。实时窗口与离线连续预处理非等价。

## 本轮收口修复

1. 堵住已被公式校验否定的来源经单通道兜底重新进入 ROI 的路径；实时已验证 ROI 缺源时显式不可用，不按名称偷偷重选。
2. live Peak/CoG/compare 均要求 Complete 且采用值有限；被拒绝窗口中的有限诊断 CoG 不再进入趋势。
3. live 默认模式与后端采用值一致：Peak 为主线，CoG 为参考或回退标记，避免隐藏选择器后仍默认绘制另一口径。
4. 修正审计 mock 的关键字参数、30/5 默认断言与真实录音独立审计的 ROI/specparam 口径；回归比较支持新增 Unicode 诊断元数据，并验证篡改可检出。
5. 补全测试隔离：实时 API 测试拥有并清理自己的协调器；WPF 测试加载生产应用资源；目录联接验证缓存清理的 reparse-point 保护，无需符号链接权限。
6. 同步算法文档、最终设计、任务和两份 OpenSpec 主规范，保留其余要求。四份算法文档原有 skip-worktree 标记已解除，确保本轮文档进入提交。

## 验证结果

| 范围 | 结果 |
| --- | --- |
| 后端全量 `pytest -c backend/pyproject.toml backend/tests -q -ra` | 1993 passed、0 failed、2 skipped，333.38 s；9 warnings |
| 后端 `-m gate -q` | 60 passed、0 failed；1935 deselected、2 warnings |
| 桌面 Release 全量，隔离 `--artifacts-path` | 1886 passed、0 failed、1 skipped，53 s |
| 文件规模 `backend/scripts/check_file_sizes.py` | 通过；新增业务文件均未超过 400 行，原有超限继续按登记控制 |
| `git diff --check` | 通过 |
| `openspec validate upgrade-iapf-specparam-diagnostics --strict` | 通过 |
| `openspec validate --specs` | 91 passed、0 failed；仓库其他规范既有 Purpose 占位警告保留 |

初次全量中的失败均已处理，未通过排除失败用例获得上述结果。后端仍跳过：Windows 无符号链接创建权限的测试、要求 numpy==2.2.6 的 TNK 冻结参考（本机为 2.5.4）；未改写 TNK 历史证据。桌面跳过项为未配置真实录音 HTTP 导出验收。第三方弃用和坏数据边界警告未在本专题扩大修整。

## 性能实测

脚本：`backend/tests/iapf_diagnostics_benchmark.py`；固定种子合成 5 通道、250 Hz、V/float64，实际 ROI 为 Pz 单源，覆盖真实连续预处理、Welch、specparam 和产物读取；不等于用户 32 通道真实录音验收。每次使用独立临时数据库和产物，冷算不复用既有分析结果；热读 101 次，强制禁止模型 fit。标量与诊断执行/存储交替各测 4 次，以中位数比较增量。

| 时长 | 完整窗/拟合次数 | 冷算总时长 | 预处理/PSD/拟合累计 | 主产物写入 | 热读 P50/P95 | 诊断增量 | 进程峰值工作集 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 180 s | 31 | 0.440 s | 0.079 / 0.031 / 0.119 s | 0.067 s | 20.2 / 38.6 ms | 6.7% | 189.3 MiB |
| 1800 s | 355 | 2.989 s | 0.682 / 0.275 / 1.094 s | 0.378 s | 125.3 / 190.9 ms | 7.7% | 285.8 MiB |

细分耗时按方法计时，有嵌套/调用开销，不能相加后声称等于全部总耗时。峰值为进程累计峰值，不是算法独占增量。180 s 测量期间有后台全量测试；最终 1800 s 在全量结束后用隔离日志目录复测。两项均达到本计划 P95<=200 ms、诊断增量<=25% 的本机目标，不能外推所有硬件或长录音。完整测量值保存在 `2026-12-01-iapf-specparam-benchmarks.json`。

重现方式（PowerShell，存储目录请使用临时目录）：

```powershell
$env:BRAIN_STORAGE_ROOT = 'D:/AI/EEG-platform/.artifacts/iapf-benchmark-storage'
& backend/.venv/Scripts/python.exe backend/tests/iapf_diagnostics_benchmark.py --duration 180 --output .artifacts/iapf-180.json
& backend/.venv/Scripts/python.exe backend/tests/iapf_diagnostics_benchmark.py --duration 1800 --output .artifacts/iapf-1800.json
```

## 版本、归档与交付限制

IAPF 为 `official-iapf-v7-specparam` / `iapf-runtime-v12-specparam-posterior-roi`；Theta/Beta 为 `official-theta-beta-v6-specparam` / `theta-beta-runtime-v7-iapf-roi`；个体化 BrainBeat 为 `official-brainbeat-individualized-v2-specparam-relative` / `brainbeat-individualized-runtime-v3-specparam-roi`。本轮新核心此前尚未提交发布，收口包含在这次升级身份中；经典 BrainBeat、标准模式公式及 TNK 契约不变。

新增 `algorithm-result-boundary-20261201.json/.npz` 作为新版证据；旧冻结文件保留，current 目录契约快照仅同步对应升级模块。归档目标为 `openspec/changes/archive/2026-12-01-upgrade-iapf-specparam-diagnostics/`，主规范已逐项比对同步，其他 change 不归档。

未执行真实硬件采集、人工双谱图观感和临床验证；部署须同步重启后端与桌面端。未跟踪的 `设计/eeg-process-main/` 仅作为本地参考，不随本轮提交。
