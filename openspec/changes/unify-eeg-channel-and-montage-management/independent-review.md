# Phase 7 独立验收记录

Phase 7 仍有待验收项。改前复现和改后复验均只读访问原始录音，使用隔离的录音元数据。共同参考仅在隔离环境中模拟，PN00-1 的真实采集参考仍未知。

## 改前复现

1. 3.3、5.5 需重开。对 PN00-1 的普通导入，从 require_recording 取得共同参考候选 ID。未调用 confirm_shared_reference 时，select_analysis_montage 仅传录音和候选 ID 即成功。调用确认后再 revoke_shared_reference，重新选择仍成功。撤销后新建 SourceLocalizationService，以原 ID、REF、29 个通道和 [1176,1196) 秒发起 analyze，得到 SOURCE_LOCALIZATION_OK、12 帧。recordings.py 的确认校验只在传入确认 ID 或修订时执行，source_localization_service.py 第 317 行没有传入两者。验收要求未确认、已撤销、旧修订、跨工作区及直接读取路径均拒绝，确认有效时才可计算。
2. 3.4、3.5、4.2 需重开。确认后遍历输入状态 derived_options 中 available 为真的 ID，以刷新后的录音逐个调用 select_analysis_montage。平均、纵向双极、横向双极均返回 ANALYSIS_MONTAGE_UNSUPPORTED。录音目录和派生目录没有共用可执行解析入口。复验需从桌面选择经后端读取到结果证据，确保展示可用的 ID 均可执行。
3. 4.3 需重开。WPF 的 CommonReferenceConfirmed 更新本地工作区。生产桌面源码未找到新增 input-state、shared-reference/confirm、channel-presentation 或 derived-montage/validate 路由的调用。需核实两工作区隔离、撤销、关闭及重开后端状态。

## 通过项与边界

- [1176,1196) 秒 512 Hz，29 路 × 10240 点，核对顺序与逐点原始值一致。
- 将 Fp1、F7、Cz、M1、M2 的 10、4、1、2、6 µV 转为伏特直接送入生产投影读取器。原始、前三项 AVG、双耳、正向和反向双极分别得到 10、5、6、6、-6 µV。该项仅验证投影数值。
- OpenSpec 严格校验及 git diff --check 通过。git status 未见新增常见录音和权重文件，尚未核查最终暂存内容。

## 改后复验

- PN00-1 的 EDF 在 [1176,1196) 秒、512 Hz 下读取 29 路各 10,240 点，与原始输入逐点相等。匹配 19 个标准电极。未确认和撤销后的选择均被拒绝，已打开的派生读取会话在撤销后也拒绝下一次读取。隔离模拟确认后，模板源定位返回 `SOURCE_LOCALIZATION_OK` 和 12 帧。
- 同一片段的平均参考（29 路）、纵向双极（18 路）和横向双极（18 路）通过独立逐点复算。双耳参考已有小样本投影手算证据，跨格式实录复算另待 7.2。
- 后端定向测试 38 项通过，2 项因筛选未执行。WPF Release 定向测试 26 项通过。WPF 确认和关闭时撤销覆盖至模拟 HTTP 传输。
- 本轮涉及的提交文件清单未发现原始录音、模型权重、数据库或临时产物。变更规范通过严格校验。

## 仍待验收

- 桌面已改为导入时保存录音声明并在回溯时恢复。旧 HTTP 会话确认接口仍使用进程内录音键，桌面新链路没有调用该接口。
- 自定义派生验证和通道显示配置的桌面 API 链路、独立算法详情中的完整派生导联实机交互仍需验证。
- 7.1 的全入口审查、7.2 的跨格式实录复算、7.4 的实际 WPF 窗口和设备验证继续保留。
