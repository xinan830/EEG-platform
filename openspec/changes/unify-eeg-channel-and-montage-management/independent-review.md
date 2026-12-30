# Phase 7 独立验收记录

结论为暂缓通过。基于当前未提交工作树，原始数据只读，复制录音元数据至临时 SQLite。以下为服务级复现，未模拟 HTTP 或桌面操作。只在隔离环境模拟共同参考，未确认真实采集参考。

## 阻断项

1. 3.3、5.5 需重开。对 PN00-1 的普通导入，从 require_recording 取得共同参考候选 ID。未调用 confirm_shared_reference 时，select_analysis_montage 仅传录音和候选 ID 即成功。调用确认后再 revoke_shared_reference，重新选择仍成功。撤销后新建 SourceLocalizationService，以原 ID、REF、29 个通道和 [1176,1196) 秒发起 analyze，得到 SOURCE_LOCALIZATION_OK、12 帧。recordings.py 的确认校验只在传入确认 ID 或修订时执行，source_localization_service.py 第 317 行没有传入两者。验收要求未确认、已撤销、旧修订、跨工作区及直接读取路径均拒绝，确认有效时才可计算。
2. 3.4、3.5、4.2 需重开。确认后遍历输入状态 derived_options 中 available 为真的 ID，以刷新后的录音逐个调用 select_analysis_montage。平均、纵向双极、横向双极均返回 ANALYSIS_MONTAGE_UNSUPPORTED。录音目录和派生目录没有共用可执行解析入口。复验需从桌面选择经后端读取到结果证据，确保展示可用的 ID 均可执行。
3. 4.3 需重开。WPF 的 CommonReferenceConfirmed 更新本地工作区。生产桌面源码未找到新增 input-state、shared-reference/confirm、channel-presentation 或 derived-montage/validate 路由的调用。需核实两工作区隔离、撤销、关闭及重开后端状态。

## 通过项与边界

- [1176,1196) 秒 512 Hz，29 路 × 10240 点，核对顺序与逐点原始值一致。
- 将 Fp1、F7、Cz、M1、M2 的 10、4、1、2、6 µV 转为伏特直接送入生产投影读取器。原始、前三项 AVG、双耳、正向和反向双极分别得到 10、5、6、6、-6 µV。该项仅验证投影数值。
- OpenSpec 严格校验及 git diff --check 通过。git status 未见新增常见录音和权重文件，尚未核查最终暂存内容。
- 7.1–7.5 保留未完成。未完成全入口审计、跨格式对照、实机与 WPF 目视验收。未跑全量测试。修复后需重新独立验收。
