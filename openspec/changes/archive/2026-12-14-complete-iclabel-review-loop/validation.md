# ICA 审查闭环收口验证

日期：2026-12-14。主环境为 Windows x64、CPython 3.12.0。
本次验收范围是确认、持久化、应用门禁和桌面状态；不重新定义 ICLabel 分类公式。

## 本次定向检查

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_iclabel_review_loop.py backend/tests/test_entropy_complexity_map.py backend/tests/test_ica_clean_signal_preservation.py -q --tb=short
```

与熵值模块共享一次执行：**11 passed，3 warnings，11.96 秒**。
涵盖建议/人工选择分离、决策恢复、失效指纹 409、实际 ICLabel 对三个固定种子的
干净空间源保护及显式误删脑源后的节律损失。熵值部分的检查不算作 ICA 分类准确率。

```powershell
dotnet test desktop-client/BrainPlatform.Desktop.Tests/BrainPlatform.Desktop.Tests.csproj -c Release --no-restore --filter 'FullyQualifiedName~EntropyViewModel|FullyQualifiedName~OpensEntropyPanel|FullyQualifiedName~IcaReviewDialog_SupportsKeepAll|FullyQualifiedName~IcaConfirmation_' --verbosity minimal
```

与熵值模块共享一次执行：**9 passed，0 failed**，Release 编译成功。
涵盖全部保留、建议/选择区分、确认回执、网络失败、错误回执及输入变化后的迟到响应。

已有的确认安全门与共享预处理回归见
[PAC 联合验证](../2026-12-14-add-phase-amplitude-coupling-pac/validation.md)：
74 项后端结果中包括 `test_ica_confirmation_gate.py`，本次不重复执行。

## 边界

没有进行手动 WPF 操作、新的真实录音实验或全仓回归。
上述干净源测试支持节律保护的特定合成场景，不证明所有录音或所有伪迹的分类准确率。
缺少确认、选择不匹配或模型过期仍返回结构化 409；应用阶段禁止静默拟合和自动删成分。
