# 联动会话工程验收

## 第 9 组：联动输入一致性

- WPF Release 定向回归 380/380 通过（RecordingReviewViewModelTests、ReviewWaveformLinkHighlightTests、ReviewPanelCursorPolicy 过滤器），后端精确频谱区间、分析窗口和参考资格 31/31 通过。
- 新增 9 个自动化用例：固定/跟随模式修改坏段策略和阈值后各只刷新一次，重算期间禁止导出；3D 慢请求重算中从 80 秒跳到 81 秒，旧请求取消、两面板使用 31–81 秒。功能连接独立修改或解除同名频段后不必换窗即可恢复匹配结果的导出资格。
- 布局增加可选 session_independent_band 和 specparam_fit_range，缺少独立标志的原会话布局按已保存的不同频段恢复。验证重开、换窗、修改全局频段和 FOOOF 三档预览、实发请求及恢复。测试使用 WPF 模拟客户端，不代替 7.2 实机验收。

## 前期验收记录

- 编辑器布局：Release STA 测试打开真实 WPF 编辑器，检查 420×360 和 688×592 的两列/三列布局、时长回推、清空、全选、跟随模式、Alpha 标识、执行明细与关闭不提交。使用测试录音提供器渲染窗口内容并查看空选、四项选择、全选、展开明细与窄屏效果。该验证不覆盖 7.2 的真实录音交互、物理鼠标与系统 DPI 切换。

- WPF Release 全量：2154 通过，0 失败，1 跳过（真实 HTTP 信号导出环境未配置）。新增 ReviewSessionTests 6 项包含首次注册、增减、冻结、布局恢复、慢请求、失败重试和六面板换窗。六面板为 PSD、RBP、静态连接、模板源定位、微状态和谱分解，30–80 → 100–150 秒核对引用、顺序和区间。旧单面板布局误判问题修正后重跑通过。
- ReviewCursorConsistencyTests 使用测试提供器覆盖 12 面板 × REF/AVG/Cz × 坏段 none/reject。不是全套预处理、人工 ICA 或真实录音实测。
- 后端 test_exact_spectral_windows、test_review_analysis_intervals、test_review_reference_eligibility：31 通过。后端协议、算法、MRI 与头模无修改。
- 操作见 docs/review-analysis-session.md。旧弹窗及代码隐藏已删除，旧对话框模型只作为 LegacyLinkDialogFixture 编译进测试工程。旧来源链仅兼容非统一时间窗或焦点通道布局。新布局以可选 session_v1_follow 扩展原格式。临时目录内先保存旧四联，再保存会话并验证 .legacy 字节不变；覆盖恢复后读取原标识、全部成员配置、无会话字段。清理后 Release 全量 2154 通过、0 失败、1 跳过。
- 另增 STA 实窗测试 Narrow_editor_previews_reverse_selection_without_committing，单独运行通过。420×360 显示编辑器，反向输入 80→30，核对区间、时长改为 20 后起点 60、按钮可见不越界、关闭未提交。起点是框选回调，不含物理鼠标操作。
- 实录：1000 Hz、149.982 秒，本地临时库注册采集 REF、全部采集输出平均 AVG 和指定 Cz 负端（排除自身）。通过 RunService 调用 PSD/RBP/STFT 静态计算，Fz、坏段 none/reject、[30,80) 和 [81,131) 秒，共 36/36 完成。断言 actual_range、配置导联 ID 和坏段策略，源文件校验和一致。Cz 为离线指定参考；未验证实时采集或人工 ICA。
- 额外的 real_recording_regression 全算法基线在 REF/iapf/static 的 regression_reference.check_spectrum 缺 frequencies_hz 报 KeyError，未生成新基线。此项独立证据核对未通过，不能据此判断 iAPF 计算正确或错误。
- 7.2 待实机：高 DPI 下真实 Shift 拖动与键盘、长录音六面板渲染、停播与重开。当前桌面窗口最小化，Windows 自动化不支持组合键拖动。按操作说明核对高亮、有效区间和导出，未以自动化替代。
