# 熵值地图收口验证

日期：2026-12-14。主环境为 Windows x64、CPython 3.12.0。
当前版本为 `entropy-complexity-v2-channel-quality`。

## 本次定向检查

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_iclabel_review_loop.py backend/tests/test_entropy_complexity_map.py backend/tests/test_ica_clean_signal_preservation.py -q --tb=short
```

与 ICA 模块共享一次执行：**11 passed，3 warnings，11.96 秒**。
熵值用例覆盖 AntroPy 排列熵和独立 Shannon 参考、周期/噪声/平坦/短信号、
Nyquist、不拼接坏段、非皮层通道排除、API 来源记录、通道级/全局/辅助坏段、
非有限样本、绝对样本区间裁剪以及输入和通道顺序不被修改。

```powershell
dotnet test desktop-client/BrainPlatform.Desktop.Tests/BrainPlatform.Desktop.Tests.csproj -c Release --no-restore --filter 'FullyQualifiedName~EntropyViewModel|FullyQualifiedName~OpensEntropyPanel|FullyQualifiedName~IcaReviewDialog_SupportsKeepAll|FullyQualifiedName~IcaConfirmation_' --verbosity minimal
```

与 ICA 模块共享一次执行：**9 passed，0 failed**，Release 编译成功。
熵值部分覆盖表格格式、指标切换、CSV 和 Review 面板打开/关闭。

## 边界

三条警告分别涉及 TestClient 的 httpx、AnyIO 接口弃用以及 MNE montage 名称弃用。
本次没有全仓回归、手动 WPF 操作或新的真实录音实验。
只交付分离的归一化排列熵和频谱熵；不可用通道不填零，不生成诊断或综合复杂度分数。
