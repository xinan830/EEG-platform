# 独立 EEG 算法共享处理与溯源契约

状态：独立算法迁移的工程契约，非临床验证。参考源码及合成数值基线见 `backend/tests/fixtures/eeg_process_reference_manifest.json`。

## 处理顺序

```text
原始信号 (samples, channels)，float64，V
  → 校验导联角色公式与参考身份
  → 必要时在时域合成虚拟 Oz(t) = (O1(t) + O2(t)) / 2
  → 平台共享零相位 1–50 Hz Butterworth 带通及已配置陷波
  → 算法按自身频谱范围截取、积分或拟合
```

导联列顺序必须与 `channel_order` 一一对应；窗口使用半开样本区间 `[start_sample, end_sample)`。虚拟 Oz 必须先由同一采样点、同一参考的 O1/O2 时域信号合成，再进入共享滤波。源通道质量证据要分别保留，避免相消掩盖伪迹。

平台滤波由离线/实时共享预处理服务唯一负责。独立算法只消费已预处理信号或由该服务生成的频谱，不得在算法包再次带通或陷波。算法自己的谱范围是读数/拟合/积分边界，不是额外滤波。已发布 IAPF 保留其兼容冻结处理路径；共享角色逻辑的抽取不得改变其顺序、输出或证据。

## Provenance 扩展结构

每个新算法结果的 provenance 扩展使用 `kind: "scientific_pipeline"`，其 `data` 至少包含：

```json
{
  "contract_id": "shared-eeg-preprocessing-v1",
  "signal": {
    "dtype": "float64",
    "unit": "V",
    "layout": "samples_by_channels",
    "channel_order": ["Pz", "Oz"]
  },
  "electrode_roles": {
    "validation": "formula_verified",
    "reference_identity": "<resolved reference identity>"
  },
  "virtual_oz": {
    "applied": false,
    "source": null,
    "source_channels": []
  },
  "shared_preprocessing": {
    "applied_once": true,
    "bandpass_hz": [1.0, 50.0],
    "filter": "butterworth_order_4_sos",
    "phase": "zero_phase",
    "notch_hz": 50.0,
    "scope": "continuous_offline_or_window_local_live"
  },
  "algorithm_spectrum": {
    "read_range_hz": [1.0, 30.0],
    "fit_range_hz": [3.0, 30.0],
    "integration_bands_hz": []
  }
}
```

`virtual_oz.applied` 为 `true` 时，`source` 固定为 `virtual_o1_o2_mean`，`source_channels` 按计算顺序列出 O1、O2。算法没有使用拟合或积分范围时，相应范围为 `null` 或空列表，不得以默认频段冒充实际计算。

## 参考及复现边界

冻结 manifest 记录上游源码哈希、依赖版本、合成信号公式、通道顺序、单位及数值输出摘要。参考输出只代表该冻结环境中的核心公式基线；平台统一零相位预处理与上游实时因果滤波不同，端到端结果不承诺逐位一致。日常构建和 CI 不读取本机忽略目录 `设计/`。
