# 个人 MRI 定位（研究用途）

重启本机后端和重新编译的 WPF。录音回溯 → 3D 源定位（模板）完成分析 → 在 MRI 中定位 → 打开 MRI。保留原始扫描，支持 .nii、.nii.gz、.mgh、.mgz。完整头部的三维体渲染可能遮挡皮层，请用三切面核对位置。

## 自动配准 · 模板映射

选择方向、毫米单位明确的单幅全脑 T1。WebView 将标准与本地的降采样强度网格、体素到 RAS 矩阵、文件摘要经 WPF 传到本机 POST /api/source-localization/register-mri。无 WebSocket 变更。仅在当前分析快照有效时接受返回。切回仅浏览会取消客户端等待，已开始的后端计算可能完成并缓存。

t1-ras-ncc-v1 用平移、旋转和三轴正尺度拟合 MNI152 → scanner RAS mm。按模板内采样点归一化相关优化，用留出点要求相关 ≥ 0.48、覆盖 ≥ 98.5%、优于左右反射对照，拒绝接近参数上限的结果。工程阈值尚未通过个人数据标定。不能识别所有方向标错的文件，不等同于非线性配准或个体求解。核对左右、脑室和已知解剖标志，勿把相关分数解释成毫米精度。

成功后显示映射点；切换整窗 RMS、Mean、有效帧或从皮层选点进入时跟随目标。409 表示配准拒绝，422 表示请求格式错误。失败仅浏览，越界复位；恢复标准 MRI 返回最新模板点。缓存位于后端存储根目录 individual-source/registration，以算法版本、摘要和网格内容区分，只保存变换、摘要和质量指标。

## 可选人工标志点

在仓库根目录执行 backend\.venv\Scripts\python.exe backend/scripts/fit_mri_registration.py T1.mgz landmarks.json link.json。选择“配准展示 · 选 JSON…”加载 link.json。landmarks.json 需要 reviewed（人工复核后为 true）、mri_sha256、template_sha256（两文件 SHA-256 小写）、direction 为 MNI152_to_scanner_RAS_mm、fit 与 check 数组。每行为 [模板X,Y,Z,个人X,Y,Z] mm，至少 6 对分布于三维的拟合点、3 对独立检查点，点距至少 5 mm，最大残差不超过 5 mm。复核字段为本地声明，不是签名。

## 个体重算 · 研究

外部完成同一受试者的 FreeSurfer/MNE 重建。准备 T1.mgz、subject-src.fif（双侧 MRI 皮层）、subject-bem-sol.fif（三层）、subject-trans.fif（head → MRI 刚体）、electrodes.json。电极结构为 {"frame":"mne_head_mm","positions":{}}，positions 必须填入本次实测的 Fp1 Fp2 F7 F3 Fz F4 F8 T3 C3 Cz C4 T4 T5 P3 Pz P4 T6 O1 O2 各自 [x,y,z] 毫米。头皮最近顶点距离中位数 ≤10 mm、最大 ≤20 mm。

运行 backend\.venv\Scripts\python.exe backend/scripts/prepare_individual_source.py 资料目录 录音ID --draft。人工核对 review.json 的录音、摘要、配准和实测电极后，按事实确认 reviewed、geometry_reviewed、electrodes_measured，去掉 --draft 重跑。使用与服务相同的 BRAIN_STORAGE_ROOT（默认 storage），安装到 individual-source/影像摘要/录音ID摘要。导入原 T1.mgz 后选个体重算。缺资料时拒绝，不回退模板。

POST /api/recordings/{recording_id}/source-localization/individual 绑定分析、MRI、导联和预处理快照。按分析通道顺序读取 V、float64，绝对秒半开窗，分清洁段采样，平均参考投影，SNR 3、depth 0.8、loose 0.2。返回无量纲整窗 RMS、幅值均值和各帧峰值（scanner RAS mm），空帧无定位，不在标准皮层绘制个人结果。真实个体全流程尚待验收。
