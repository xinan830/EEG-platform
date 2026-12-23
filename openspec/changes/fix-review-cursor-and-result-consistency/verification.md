# 回溯游标与结果一致性验收

## 桌面调度

Release 测试套件首次运行通过 1983 项，跳过 1 项，失败 0 项。随后以本机回环地址、内置录音副本和临时输出目录配置真实导出测试，单独补跑通过 1 项，核对 EDF 和 BDF 均为 149982 个采样点、28 通道。两次合计覆盖 1984 项。

本次新增 ReviewCursorConsistencyTests.cs 中 21 个用例，使用测试客户端和适配器验证请求调度。

| 场景 | 断言 |
| --- | --- |
| 九个按窗面板 | 默认关闭跟随，点击及拖动不重算。启用后播放中不发游标请求，暂停后补算一次 |
| 功能连接 | 无效 Delta 不能借用先前结果固定 A/B，修正后恢复。录音首端相同请求去重，迟到结果保留播放提示 |
| PSD、RBP、STFT | 锁定 50–70 秒，更改坏段策略及阈值后请求仍为原区间。解锁使用最新预处理参数 |
| STFT 通道 | 仅联动 F7 时，移动时间游标仍能读取新窗 |
| 频段数值、自定义频段 | PSD 锁定时独立更新到 75 秒，关闭子面板不会解除 PSD 时间锁 |
| 首次联动 | 功能连接、PSD、RBP、STFT 修复前均发出两次请求，修复后仅一次 |

## 真实数据

使用发布目录内置录音副本，1000 Hz，共 149982 个采样点。临时数据库与产物目录隔离。利用既有 regression_recording.source_setup 校验读取并构造 REF 和 AVG 输入。调用生产服务，不经 WPF 窗口。前后全部源文件摘要相同。

| 服务 | 条件 | 验证 |
| --- | --- | --- |
| DynamicWindowService | PSD、RBP、STFT × REF/AVG × 无额外预处理或 reject（310 µV） | 12/12 ready，实际范围均为 [50000,70000) 样本，即 [50,70) 秒 |
| ConnectivityService | Alpha wPLI × REF/AVG × 同上两种预处理 × [0,30)、[20,50)、[50,70) 秒 | 12/12 实际区间匹配，19 通道矩阵有限且对称。三个窗口分别保留 15、15、10 个有效子段 |

真实录音触发并行滤波后，修复前 12 个频谱和时频请求中有 10 个失败。跟踪到 block_filter._filter_channel 中的取消回调跨线程访问 SQLite。修复仅允许该任务的只读状态连接在互斥保护下由滤波线程共享，其他连接默认限制线程归属。四线程回归覆盖并发读取及订阅取消可见性。

以上仅验证调度、窗口与基本结果属性。reject 在所选窗口没有剔除子段。未启用人工确认 ICA，未做全算法数学真值比对、WPF 实机目视或冻结包验收。

## 复跑

```powershell
dotnet test desktop-client/BrainPlatform.Desktop.Tests/BrainPlatform.Desktop.Tests.csproj -c Release --no-restore
backend\.venv\Scripts\python.exe -m pytest -q backend/tests/test_analysis_montage_snapshots.py backend/tests/test_analysis_input_validation.py backend/tests/test_dynamic_window_repository.py backend/tests/test_dynamic_window_artifacts.py backend/tests/test_preview_window.py backend/tests/test_review_spectral_sources.py backend/tests/test_eeg_comparisons.py backend/tests/test_waveform_playback.py --disable-warnings backend/tests/test_dynamic_execution_state.py backend/tests/test_on_demand_admission.py backend/tests/test_on_demand_dynamic_service.py backend/tests/test_connectivity.py --tb=short --show-capture=no
backend\.venv\Scripts\python.exe backend/scripts/check_file_sizes.py
openspec validate fix-review-cursor-and-result-consistency --strict --no-interactive
git diff --check
```

后端定向回归 121 项通过，含取消、租约、动态窗口、导联、对比和播放。真实导出需另外设置 BRAIN_PLATFORM_EXPORT_RECORDING、BRAIN_PLATFORM_EXPORT_OUTPUT 与 BRAIN_PLATFORM_EXPORT_BACKEND。真实窗口矩阵为本轮本机服务调用记录，未新增独立脚本。

## 跨面板复查与整改

本轮新增 ReviewMultiPanelConsistencyTests.cs。首次运行 9 个复现场景全部失败，修复后补充已锁定面板恢复布局、参数仅改变而未计算这两种情况，最终 11 项通过。

| 场景 | 复测结果 |
| --- | --- |
| 动态连接请求阻塞期间操作功能连接 | 游标从 30 秒移至 120 秒或在 120 秒暂停，30 秒窗按 [105,135) 请求。修改 Beta 后重新计算，等待期间不能冻结旧结果 |
| 载入 Beta 20 秒布局 | 未打开、已打开、已有时间锁三种情况下，游标 60 秒均只新增一次请求，A/B 取 Beta [50,70) |
| 手动修改已联动的频段 | 时间锁保留，原频段锁解除。再次应用 Alpha 时复核旧预览。相同结果可复用，Beta 结果不能代替 Alpha |
| 两次时钟更新之间暂停 | 动态连接、CAP、HMM 三个图表均从 60.98 秒同步到 61.01 秒，关闭跟随时无额外求解 |

另外复跑本机 17 个临时复查用例，包含 9 个按窗面板的拖动、同窗去重和重开。源定位使用测试皮层服务与匹配的模拟响应。原复现脚本中等待时确认全局屏蔽生效的诊断断言，改成确认请求仍未完成且全局屏蔽已解除，并增加冻结结果与实际请求的核对。17 项均通过，与项目测试存在重叠，不合并计数。

最终在同一次 Release 全量运行中配置本机回环 HTTP 服务和内置录音副本，1995 项通过，0 失败，0 跳过。核对 EDF、BDF 及两份标签文件，源目录文件摘要未变，临时测试服务已停止。实际 EEG 仅用于本轮导出，游标与联动依赖模拟服务和可控时钟。本轮未执行 WPF 目视验收、全算法数值复算或重新打包。

## 采样边界与持续跟随复验

### 根因和修复范围

- 32.001 秒乘以 1000 Hz 的双精度乘积略小于 32001。前后端只有在整数样本除以采样率能精确还原原秒数时才恢复该整数，游标仍向下取整。联动在计算摘要和分发前按 SampleRange 约定统一起点向下、终点取最近样本（中点取偶），使用左闭右开区间。保留源定位、动态连接和包络各自的有效样本及质量门。
- 联动预检核对来源和目标，未提供频段时采用目标当前频段。静态连接至少需要五个完整分段，Delta 为 25 秒，其余频段为 10 秒。预览标注不完整尾段，结果使用后端实际区间。来源覆盖无效时不发请求，来源求解失败时停止向目标传播。目标自身的科学质量检查仍可能拒绝结果。
- 每个目标记录持续跟随来源，按来源区分更新次序。单次应用不切断其他面板的持续跟随，拒绝循环依赖。暂停和拖动结束时只补发已完成且输入仍匹配的待同步结果。
- 工作台按依赖顺序恢复。可选字段 follow_source_panel_id 仅记录面板标识，旧布局继续使用 time_source_panel_id。显式时间锁仍以当前游标为中心恢复保存的跨度，不存储录音绝对位置或个人信息。PSD、RBP、STFT 预览明确按指定窗口请求和缓存复用。
- 保持文件时间、单位、原始通道顺序、HTTP/WebSocket 契约、头模和求解公式。无需数据库迁移。回滚时前后端需配套还原，旧桌面版本无法完整表达多个跟随来源。

### 验证证据

修改前桌面首次复现实验 8 项中 7 项失败，后端精确采样边界断言也失败。修复后 ReviewLinkBoundaryTests.cs 中 18 个场景通过，覆盖错误窗口拦截、求解失败、暂停补发、单次应用、恢复、循环检查、非整采样点及双向联动。后端 43 个相关测试文件共 422 项通过，801 条警告。规模检查和 git diff --check 通过。

| 真实内置录音，1000 Hz | 预期样本区间 | 复测 |
|---|---|---|
| 32.001–52.001 秒 | [32001, 52001) | 四种条件均一致 |
| 50–70 秒 | [50000, 70000) | 四种条件均一致 |

REF、AVG 各测试关闭预处理和开启坏段剔除（峰峰值 310 µV）。8 个条件组合分别核对 PSD、RBP、STFT 的窗口响应、静态连接的实际起止时间、A/B Welch 的样本证据以及源定位原采样区间函数。合计 32 次四算法计算，另有 8 次 Welch 和 8 次源定位边界检查。源文件摘要未变。没有自动确认 ICA，没有以源定位切片检查代替三维求解，也没有执行人工桌面目视或临床验收。

最终 WPF Release 全量测试 2013 项通过，0 失败，0 跳过，包含上述 18 个场景。本地回环 HTTP 导出生成 EDF、BDF 和两份 JSON，原录音摘要一致，测试服务已停止。此次仅更新源码和验证记录，未重建便携发布包。
