# 阶段 5 复审问题修复验证

日期：2026-12-14；Windows x64 / Python 3.12.0 / WPF .NET 10 Release。
对应修复前证据：`re-review-2026-12-14.md`。

## 已完成的修复

1. `AnalysisPreprocessCache` 将共享准备拥有者取消转换为仅供内部等待者识别的信号。
   先解除失败 flight，再通知等待者；仍有效的等待者重新竞争准备权，拥有者仍收到
   自己原来的取消异常。检查取消时不依赖具体算法服务的异常类型。
   活跃拥有者的科学错误或读取超时原样传播，等待者不会静默重试。
2. 状态条的绘制和点击共用相邻中心中点定义的非重叠显示单元；最后一个端点属于末单元。
   保留后端原始窗口起止时间及状态统计口径，不再让后绘完整窗口覆盖坏窗显示区域。
3. 科学参数变化、共享输入失效和刷新开始时同步标记结果过期，覆盖 debounce、注册及取消空档。
   只有刷新前仍有效且完整请求身份相同的结果可以去重恢复；随机种子也触发刷新。
4. distinct_rows / silhouette 判重直接使用实际 float64 拟合特征。
   小差异不再被十位小数截位吞掉；主拟合产生不足 K 个非空簇时返回
   `DEGENERATE_STATE_CLUSTERS`，不生成空状态或 NaN 均值。
5. 所有状态矩阵使用统一的绝对 0–1 色标，绘制数值刻度并在面板说明单位和对角线含义。

## 实际运行的定向检查

### 后端

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_dynamic_connectivity_states.py backend/tests/test_analysis_preprocess_cache_cancellation.py backend/tests/test_pac_preprocessing.py -q --tb=short
```

结果：**17 passed**，13.91 秒；3 条已有依赖弃用/未来变更警告。
覆盖动态 API、坏段隔离、结果缓存所有权与代际、Delta、共享准备取消和失败传播、
等待者独立取消、Future 超时边界，以及非零起点 7.003 秒和重排通道的窗口一致性。

随后在小差异模式用例中补充“拟合退化不得产生空状态”的断言，仅运行该用例：

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_dynamic_connectivity_states.py -k small_but_distinct -q --tb=short
```

结果：**1 passed，6 deselected**，7.15 秒（该项包含在前述 17 项中，不能相加为 18 项）。

### 桌面端

```powershell
dotnet test desktop-client/BrainPlatform.Desktop.Tests/BrainPlatform.Desktop.Tests.csproj -c Release --no-restore --filter 'FullyQualifiedName~DynamicConnectivity' --logger 'console;verbosity=minimal'
```

结果：**4 passed，0 failed**；Release 编译通过，测试执行 259ms。
存在本轮未修改的其他测试文件的 3 条编译/分析警告。

- 真实 STA WPF 离屏渲染：16 秒所在的不可用显示单元保持灰色，20 秒有效单元有状态色。
- 同一显示映射验证点击命中、中点边界、区间外不命中以及末端点行为。
- 真实矩阵渲染验证：不同状态中 0.2 和 0.8 的边按同一绝对色标呈现不同颜色。
- 请求场景验证：参数变更立即禁用导出；晚到且忽略取消的旧响应仍被拒绝；
  同身份刷新可去重；debounce 期间取消不会恢复旧结果导出；共享输入失效立即禁用导出。
- CSV G17 数值、来源记录和 Delta 25 秒选项检查保持通过。

### 静态门禁

- `openspec validate add-dynamic-functional-connectivity-states --strict --no-interactive`：通过。
- `backend/scripts/check_file_sizes.py`：退出 0；本轮业务文件均低于 400 行。
- `git diff --check`：退出 0，仅有已有 LF/CRLF 提示；另按文本行检查本轮修改及未跟踪文件，空白检查通过。不把整个工作区既有改动归为本次修改。

## 验收边界

这是缺陷定向工程验证，不是临床验证或真实录音科研结论。
本轮没有重跑全仓后端/桌面测试，也没有执行代表性真实录音及桌面人工端到端验收。
任务 4.3 继续未勾选；阶段 5 不据此归档或进入阶段 6。
