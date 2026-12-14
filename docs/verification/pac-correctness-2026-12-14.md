# PAC 正确性与生命周期修复验证（2026-12-14）

## 范围与结论

本轮对应 `add-phase-amplitude-coupling-pac` 的修复任务 5.1–5.5，以及
`review-standard-template-source-localization` 的任务 3.1。当前科学版本为
`pac-tort-mi-v2`，资产检查版本为 `template-source-gate-v2`。
工程验证通过；没有新增依赖、修改参考选择规则、运行真实长录音或执行源定位求解。

## 已确认根因与结果

| 根因 | 修复与证据 |
| --- | --- |
| MI 先保留六位小数，再与未取整 surrogate 比较 | MI、p、BH-FDR q 全程保留精度。弱调制夹具 MI ≈ 1.5103293687561507e-6，p=1；q=2/201 不被取整。 |
| 整段预处理先滤波，后切坏段，可能先传播 NaN 或坏段内容 | PAC 使用独立 `contiguous_clean_segments` 身份；原始投影信号先 QC、先屏蔽，再逐连续有效片段滤波。EDF 夹具仅改变已拒绝区间内容时，PAC 结果完全相同。 |
| 辅助参考仍跨目标坏段滤波 | 新作用域下辅助参考按任一 EEG 输出无效行保守切分；参考坏段内注入脉冲不改变有效输出。 |
| 自适应振幅带超过预处理通带或进入陷波 | 明确返回带通不支持／陷波相交原因，不扩大用户滤波或 ICA 快照。此规则是明确的支持范围策略，不把实际滤波器描述成理想砖墙。 |
| MI 有效但置换不可执行，被当成普通不显著 | 增加独立 `inference_status_matrix`、`tested_cell_count`；短片段保持 MI，p/q 为 null，并显示和导出原因。 |
| 通道子集或顺序改变随机数消费顺序 | 随机种子绑定通道和频率格；相同数据、参数、种子下，重排／子集不改变该格 p，q 仍取决于显式检验族。 |
| HTTP 取消只停止客户端等待，后台仍计算 | 异步断开监视器向工作线程发出取消；算力准入、准备块、连续片段、频率格和置换循环检查取消，退出前等待线程响应。 |
| 等待共享预处理无法取消，缓存失效后旧任务可回写 | 等待方可独立取消；检查完成恰好落在超时边界的竞态；PAC 缓存读取与发布检查 generation，返回独立响应及当前 request_id。 |
| 播放旧请求的 finally 丢弃手动待刷新请求 | 待执行请求保存自身刷新选项；延迟旧响应不能覆盖新参数结果，关闭面板后不能写回。 |
| 首次算全通道，后来算选中通道，比较族不一致 | WPF 从首次就显式请求 selected 作用域；首次由后端确定首个合格通道。未计算的通道不再显示别的通道结果。 |
| CSV 丢失精度及计算来源 | 数值使用 round-trip 格式，包含推断状态和完整后端响应元数据／provenance。 |
| 资产哈希匹配就宣布源定位可用 | `assets_verified` 与 `available` 分开；任意匹配哈希的字节仍不能授权求解，返回 `SOURCE_MODEL_SCIENTIFIC_VALIDATION_REQUIRED`。 |

## 验证命令与实际结果

Windows x64，Python 3.12.0；未改变锁定依赖版本。

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_pac_tort_mi.py backend/tests/test_pac_integrity.py backend/tests/test_pac_preprocessing.py backend/tests/test_source_localization_gate.py backend/tests/test_artifact_reference_channels.py backend/tests/test_ica_confirmation_gate.py backend/tests/test_prepared_source_cache.py -q --tb=short
```

结果：**74 passed，14.57 秒**。覆盖数值精度、频率校验、坏段／NaN、真实 EDF 导入链路、辅助参考、取消、共享缓存边界、ICA 确认安全门及资产门禁。

```powershell
dotnet test desktop-client/BrainPlatform.Desktop.Tests/BrainPlatform.Desktop.Tests.csproj -c Release --no-restore --filter 'FullyQualifiedName~PacViewModel|FullyQualifiedName~PacManual|FullyQualifiedName~PacClose|FullyQualifiedName~OpensPacPanel' --verbosity minimal
```

结果：**5 passed，0 failed**；Release 编译成功。包含播放请求期间手动改参、延迟响应、关闭面板、通道显示、完整精度 CSV 和推断原因。

- `openspec validate add-phase-amplitude-coupling-pac --strict`：通过。
- `openspec validate review-standard-template-source-localization --strict`：通过。
- `check_file_sizes.py`：退出码 0；相关新增业务文件均少于 400 行。
- `git diff --check` 与新增 Python 文件尾部空白检查：通过。

## 环境修复及检查边界

初轮扩展回归有两项 `test_artifact_reference_channels.py` 失败：`environment.numpy` 为
None。确认 NumPy 实际运行与锁定版本均为 2.5.5，但环境还残留只有 `licenses/` 的
`numpy-2.5.4.dist-info`。已将该残留移至本地 `backend/.tmp/environment-repair/` 备份，
没有删除文件或重装依赖。随后版本读取为 2.5.5，上述两项包含在最终 74 项通过结果中。

最初的桌面筛选 `FullyQualifiedName~Pac` 额外命中了 87 项，86 通过、1 失败；失败是
`ExportToolbarDoesNotReserveSpaceForStatusText` 的仓库源码相对路径多退一级问题，
不属于本轮 PAC 代码。没有把该次结果算成全量通过，也没有修改该测试或导出功能。

本次没有运行全仓测试、手动 WPF 冒烟或真实长录音性能基准。验证结果支持本轮明确的
数值和工程契约，不证明真实记录中的耦合来自神经活动而非残余伪迹。取消是协作式的，
单次数值库调用返回前不强制终止线程；3D 源定位仍等待许可、几何、求解器和模拟误差验收。
