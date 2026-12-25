# 回溯精确区间验收

## 使用及兼容性

更新配套后端和桌面端并重启。在 RBP 的跨面板联动中选时间窗、输入 50 和 90，选择目标后确认。单次应用保留 [50,90) s；如启用持续跟随，游标定位至 90 秒，后续按游标终点回看 40 秒，起始不足从零补足；解除后恢复普通浏览。由各面板现有能力决定是否可接受该范围，例如 CAP 至少 30 s，模板源定位最多 60 s。各自有效片段仍受质量门与分段要求约束。

现有 POST /api/analysis-windows/ensure 按需契约扩展，仅在此端点支持 PSD、RBP、STFT 的 config.mode=exact。time.start_s、time.end_s 为文件绝对秒；cursor_sample 为半开区间终点。禁止同时发送动态窗长、步长及其别名。例：1000 Hz 的 RBP 请求（其他通道、导联和预处理按当前录音快照填入）：

```json
{
  "recording_id": "<recording_id>", "algorithm_id": "rbp", "cursor_sample": 90000,
  "config": {
    "algorithm_id": "rbp", "mode": "exact", "time": {"start_s": 50, "end_s": 90},
    "channel": "Fp1-REF", "channels": ["Fp1-REF"], "notch_hz": 50
  }
}
```

请求受理与结果轮询、质量和单位沿用原契约。冲突或无效区间返回 422 WINDOW_REQUEST_INVALID；游标与终点不一致返回 422 WINDOW_CURSOR_INVALID，保留 message 和 request_id。普通 dynamic 的预设不变。最短时长比较只容许终点一个浮点表示单位的误差，入算仍检查实际样本数量。队列恢复从已存精确配置重建，端点与模式参与身份校验。

## 验证结果

- 在隔离临时库注册用户授权的 WPF 录音，1000 Hz、REF、50 Hz 陷波，通过 FastAPI TestClient 请求并轮询 [50,90) s。RBP 与 PSD 各 21 导、STFT 单导 Fp1-REF：均 ready / clean，范围 [50000,90000)。首次运行前后源文件摘要一致。补充检查 RBP 相对 Alpha 与 PSD Alpha 平均谱密度地形图：均 ready，范围 50–90 s。补充检查退出时临时 SQLite 被占用，系统策略阻止自动删除该次临时目录，未改动原录音。
- 后端 60 项通过：`test_exact_spectral_windows.py`、`test_on_demand_psd_api.py`、`test_on_demand_rbp_api.py`、`test_analysis_config.py`、`test_official_algorithm_run_config.py`、`test_stft_on_demand_capability.py`、`test_psd_on_demand_capability.py`。含 15、40、40.37、120、4 s、非整数起点、录音尾部、错误不入队、会话配置重放、20 s 新旧路径返回数组数值对照。未模拟操作系统崩溃。
- WPF Release 过滤 FullyQualifiedName~.Review.：895 通过，1 项未配置真实 HTTP 导出环境而跳过。补充 40 s 跟随和短窗预览测试后，定向运行 6 项通过（与上述套件有重叠，不相加）。包括 32 s 打开 RBP，指定 50–90 s；游标移至 54 s，RBP、静态连接和模板源定位共同使用 34–74 s；重复游标不重算。桌面层使用测试提供器，未做实机六面板同时点击验收，也未声称真实录音覆盖所有参考和 ICA 组合。
- OpenSpec 严格校验、文件规模及 git diff --check 通过。新增业务文件低于 400 行；既有 PSD runner 为 486 行，本次仅替换时长判定，沿用 docs/code-size-policy.json 已登记的评估。无求解公式、头模、MRI、数据库或 WebSocket 变更。
