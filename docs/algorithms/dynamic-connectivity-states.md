# 动态功能连接状态分析（`dynamic-connectivity-states-v3`）

## 接口与参数

- **接口**：`POST /api/recordings/{recording_id}/connectivity/states`
- **保留兼容性**：既有的静态单窗连接接口 `POST /api/recordings/{recording_id}/connectivity/window` 与返回契约保持不变。
- **核心请求字段**：
  - `start_s` / `end_s`：文件绝对时间区间（秒），不传 `end_s` 则取到记录末尾。
  - `metric`：`wpli`（去偏平方 wPLI）、`coherence`（平方相干）、`plv`（锁相值）。
  - `band`：`delta` / `theta` / `alpha` / `beta` / `gamma`。
  - `window_s`（2–120 s，默认 10 s）、`step_s`（0 < `step_s <= window_s`，默认 5 s）。
  - `state_count`（2–8，默认 4）、`standardize_edges`（默认 `false`）、`random_seed`（默认 42）、`repeat_count`（固定 5）。

## 绝对时间与采样网格语义

- 起点样本索引：`ceil(start_s * sfreq_hz)`；窗长样本：`round(window_s * sfreq_hz)`；步长样本：`max(1, round(step_s * sfreq_hz))`。
- 仅包含完整落入 `[start_s, end_s]` 且不超出录音总样本数的窗口；末尾不足一窗的部分自动省略。
- 返回中的所有时间均由真实整数样本索引除以 `sfreq_hz` 计算。

## 质量控制、不可用窗口与无量纲单位

- 矩阵边权保持无量纲 `[0, 1]`（`edge_weight_unit = "dimensionless [0,1]"`），每窗均复用既有 `compute_functional_connectivity`。算法版本为 `dynamic-connectivity-states-v3`，连接原语版本为 `functional-connectivity-v5`。
- 当窗口与全局或选中通道的拒收坏段相交、含非有限值、被连接原语拒收或通道基不一致时，保留该网格索引并标记 `available = false` 与稳定 `unavailable_reason`。
- 只有 `artifact_rejection.policy = "reject"` 才会依据已配置的峰峰值、肌电和手动区间产生拒收窗口；`none` 与 `annotate` 不额外触发隐藏的 300 µV 振幅门槛。连接原语默认只拒绝非有限分段，单独使用时可显式传入 `artifact_peak_uv`。
- 频带内先按每个频点使用全部干净非重叠分段估计连接，再对半开频带 `[low, high)` 中的频点估计值作算术平均；不作功率加权或频带积分。
- 状态序列与转移概率**绝不跨越不可用窗口桥接**；仅当相邻网格索引均有效时才计入转移次数（包含自转移）。

静态和动态请求的通带必须覆盖目标频段，否则返回 409 FILTER_BAND_INCOMPATIBLE。两者都按连续清洁段滤波。边权在频带平均后截断到 [0,1]，动态聚类也使用该尺度。静态 provenance.unclipped_wpli_matrix 保留截断前的去偏平方估计（非 wPLI 为 null）。动态窗口起止为网格边界，center_s 为有效完整分段的中心，provenance.analyzed_samples_per_window 为每窗实际参与的样本数。尾部不足一段时给出警告。

## 聚类诊断与非临床边界

- **绝对时间与滤波隔离**：预处理强制采用 `scope="contiguous_clean_segments"`，先屏蔽拒收坏段再分段滤波；分析仅按网格区间切片而不复制整段录音。
- **频段最短窗长**：每窗至少保留 5 个互不重叠分段，每段不少于 `max(2.0, 5.0 / low_hz)` 秒（如 Delta 1–4 Hz 至少需 25 s 窗长）。
- **无损导出与溯源**：CSV 导出保留全精度（`G17`）数值与完整 `provenance_json`、`edge_scaling`（`means`/`stds` 及排除常量边索引）、`[SilhouetteCandidates]` 与 `[Stability]`。
- 采用欧氏距离 KMeans（`n_init=10, max_iter=300`）对上三角边特征聚类；启用 `standardize_edges` 时会剔除零方差边后再标准化聚类，并在 `provenance.clustering.edge_scaling` 记录每条边的均值、标准差及排除索引，但返回的状态平均矩阵始终在**原始连接尺度**上求平均。
- 候选 `K = 2..min(8, valid-1)` 轮廓系数（最多 1,000 个确定性采样窗）与 5 次确定性种子复跑 ARI 仅作诊断参考，不自动改写用户请求的 `state_count`。
- 状态标签统一为数据驱动编号（`State 1..K`），不映射固定脑区机制，也不作为临床或病理诊断依据。
