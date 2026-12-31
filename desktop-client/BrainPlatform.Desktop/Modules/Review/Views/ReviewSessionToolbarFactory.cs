using System.ComponentModel;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using BrainPlatform.Desktop.Shared.Controls.Toolbar;

namespace BrainPlatform.Desktop.Modules.Review.Views;

internal static class ReviewSessionToolbarFactory
{
    public static (SessionToolbarController Controller, IDisposable Subscription) Create(
        RecordingReviewView view,
        RecordingReviewViewModel vm)
    {
        var tools = new List<SessionToolItem>
        {
            new("review.back", "返回项目", "文件", "关闭当前回溯会话并返回项目详情", new RelayCommand(view.RequestBack), glyph: "\uE72B", keywords: "back return close project", iconKey: "back"),
            new("review.data_info", "数据信息", "文件", "查看记录与通道元数据信息", new RelayCommand(view.ToggleDataInfo), glyph: "\uE946", defaultPinned: true, keywords: "info metadata", iconKey: "data_info"),
            new("review.export", vm.SignalExportButtonText, "文件", "导出整段原始脑电信号为 EDF/BDF", new RelayCommand(view.RequestExport), menuTitle: "导出 EDF/BDF", glyph: "\uE896", defaultPinned: true, keywords: "export edf bdf", iconKey: "export"),

            new("review.point_line", "点线模式", "视图", "显示真实采样点（缩小时自动隐藏过密圆点）", new RelayCommand(view.TogglePointLineMode), glyph: "\uE91B", defaultPinned: true, keywords: "point line sample", iconKey: "point_line"),
            new("review.waveform_overview", "全段预览", "视图", "查看整段波形概览并点击跳转", new RelayCommand(view.RequestWaveformOverview), glyph: "\uE9D2", defaultPinned: true, keywords: "overview full waveform 全段 波形 预览 跳转", iconKey: "waveform_overview"),
            new("review.annotation", "事件标注", "视图", "打开或关闭事件标注宫格", new RelayCommand(view.ToggleAnnotationTool), glyph: "\uE70F", keywords: "event annotation marker", iconKey: "annotation"),

            new("review.preprocessing", "科学预处理", "预处理", "坏导、坏段与 ICA 去伪迹配置与科学对比", vm.OpenPreprocessingCommand, glyph: "\uE9E9", defaultPinned: true, keywords: "preprocessing bad channel artifact ica", iconKey: "preprocessing"),

            new("review.rbp", "RBP 算法", "频谱分析", "相对频段功率（支持多算法并行与 2D/3D 地形图）", vm.OpenRbpAnalysisCommand, defaultPinned: true, keywords: "rbp relative band power", iconKey: "rbp"),
            new("review.psd", "PSD", "频谱分析", "功率谱密度与 2D/3D 地形图", vm.OpenPsdAnalysisCommand, menuTitle: "PSD 功率谱密度", defaultPinned: true, keywords: "psd spectrum power", iconKey: "psd"),
            new("review.spectral_values", "频段数值", "频谱分析", "按导联核查现有 PSD/RBP 结果数值", vm.OpenSpectralValuesCommand, glyph: "\uE80A", keywords: "spectral values table", iconKey: "spectral_values"),
            new("review.custom_freq", "自定义频段", "频谱分析", "核查单个频率或自定义范围的 PSD/RBP 数值", vm.OpenCustomFrequencyInspectionCommand, glyph: "\uE9D9", keywords: "custom frequency range", iconKey: "custom_freq"),
            new("review.stft", "STFT 时频", "频谱分析", "短时傅里叶时频谱分析", vm.OpenStftAnalysisCommand, defaultPinned: true, keywords: "stft spectrogram time frequency", iconKey: "stft"),
            new("review.specparam", "FOOOF 谱分解", "频谱分析", "非周期指数与候选周期峰分解 + 全脑非周期指数地形图 (specparam)", vm.OpenSpecparamAnalysisCommand, menuTitle: "FOOOF 谱分解 (非周期 + 周期峰)", glyph: "\uE9D2", defaultPinned: true, keywords: "fooof specparam 1/f aperiodic periodic exponent", iconKey: "specparam"),
            new("review.entropy", "熵值复杂度地图", "非线性分析", "归一化排列熵 (PE) 与频谱熵 (SE) 地形图与统计 (antropy)", vm.OpenEntropyAnalysisCommand, menuTitle: "熵值复杂度地图 (PE / SE)", glyph: "\uE9D9", defaultPinned: false, keywords: "entropy permutation spectral complexity 排列熵 频谱熵", iconKey: "entropy"),
            new("review.pac", "PAC 相位耦合", "非线性分析", "Tort MI 相位—幅值耦合热图、循环移位检验与 BH-FDR 校正", vm.OpenPacAnalysisCommand, menuTitle: "相位—幅值耦合 (PAC Tort MI)", glyph: "\uE9D2", defaultPinned: false, keywords: "pac phase amplitude coupling tort mi comodulogram 相位幅值耦合", iconKey: "pac"),

            new("review.faa", "FAA", "脑指标", "额叶 Alpha 不对称性（F4 - F3）", vm.OpenFaaAnalysisCommand, menuTitle: "额叶 Alpha 不对称 (FAA)", keywords: "faa frontal alpha asymmetry", iconKey: "faa"),
            new("review.iapf", "IAPF", "脑指标", "个体 Alpha 峰频率与 1/f 拟合诊断", vm.OpenIapfAnalysisCommand, menuTitle: "个体 Alpha 峰频 (IAPF)", keywords: "iapf peak alpha", iconKey: "iapf"),
            new("review.theta_beta", "Theta/Beta", "脑指标", "Theta/Beta 比值分析", vm.OpenThetaBetaAnalysisCommand, keywords: "theta beta ratio", iconKey: "theta_beta"),
            new("review.cortical_hai", "1/f · HAI", "脑指标", "皮质 1/f 斜率与快慢波分析（30 秒窗）", vm.OpenCorticalHaiAnalysisCommand, glyph: "\uE9D2", keywords: "1/f hai aperiodic", iconKey: "cortical_hai"),
            new("review.brainbeat", "脑节律", "脑指标", "脑节律指标（Fz/Pz）", vm.OpenBrainbeatAnalysisCommand, keywords: "brainbeat rhythm", iconKey: "brainbeat"),
            new("review.brainbeat_ind", "个体化 BrainBeat", "脑指标", "基于 IAPF 的相对功率 BrainBeat", vm.OpenIndividualizedBrainbeatAnalysisCommand, glyph: "\uE9D2", keywords: "individualized brainbeat", iconKey: "brainbeat_ind"),
            new("review.meditation", "冥想反馈", "脑指标", "综合分、放松度、空间分布与节律稳定性", vm.OpenMeditationAnalysisCommand, glyph: "\uE734", keywords: "meditation feedback", iconKey: "meditation"),
            new("review.fatigue", "疲劳度比", "脑指标", "Fz / Pz / Oz 个体化 θ/β 疲劳比", vm.OpenFatigueAnalysisCommand, glyph: "\uE945", keywords: "fatigue theta beta", iconKey: "fatigue"),

            new("review.connectivity", "功能连接", "脑网络", "当前时间窗脑功能连接分析（去偏平方 wPLI / 平方相干 / PLV）", vm.OpenConnectivityAnalysisCommand, menuTitle: "功能连接 (wPLI / 平方相干 / PLV)", glyph: "\uE968", defaultPinned: true, keywords: "connectivity wpli coherence plv network", iconKey: "connectivity"),
            new("review.dynamic_connectivity", "动态连接状态", "脑网络", "滑窗功能连接矩阵聚类（KMeans）、状态带、转移概率与 ARI 稳定性", vm.OpenDynamicConnectivityAnalysisCommand, menuTitle: "动态功能连接状态 (State 1..K)", glyph: "\uE9D9", defaultPinned: false, keywords: "dynamic connectivity states kmeans transition ari silhouette 动态连接", iconKey: "dynamic_connectivity"),
            new("review.envelope_cap", "包络共激活", "脑网络", "探索性频段 Hilbert 包络共激活模式（KMeans、空间分布与转移概率）", vm.OpenEnvelopeCapAnalysisCommand, menuTitle: "探索性包络 CAP (CAP 1..K)", glyph: "\uE9D9", defaultPinned: false, keywords: "envelope cap coactivation hilbert alpha beta 包络共激活", iconKey: "envelope_cap"),
            new("review.gaussian_hmm", "Gaussian-HMM", "脑网络", "观测空间多通道包络 Gaussian-HMM（Viterbi 序列、AIC/BIC 与双转移矩阵）", vm.OpenGaussianHmmAnalysisCommand, menuTitle: "观测空间 Gaussian-HMM (非 TDE-HMM)", glyph: "\uE9D9", defaultPinned: false, keywords: "gaussian hmm hidden markov viterbi aic bic", iconKey: "gaussian_hmm"),
            new("review.source_localization", "3D 源定位 (模板)", "脑网络", "标准模板 fsaverage 3D 源定位（sLORETA，受科研门禁保护，非个体 MRI）", vm.OpenSourceLocalizationAnalysisCommand, menuTitle: "3D 源定位 (fsaverage sLORETA)", glyph: "\uE9D9", defaultPinned: false, keywords: "source localization sloreta fsaverage 3d 源定位", iconKey: "source_localization"),
            new("review.microstates", "微状态", "脑网络", "静息态脑电微状态分析（数据驱动微状态地形图、毫秒序列带与转移网络）", vm.OpenMicrostatesAnalysisCommand, menuTitle: "脑电微状态 (Microstates)", glyph: "\uE9D9", defaultPinned: true, keywords: "microstates ms1 ms2 ms3 ms4 gfp transition 脑电微状态", iconKey: "microstates"),
            new("review.sleep_staging", "睡眠分期", "睡眠分析", "基于 YASA 的离线 30 秒 AASM 五期自动睡眠分期（W / N1 / N2 / N3 / R）", vm.OpenSleepStagingAnalysisCommand, menuTitle: "睡眠分期 (YASA Hypnogram)", glyph: "\uE708", defaultPinned: true, keywords: "sleep staging hypnogram yasa 睡眠分期 脑电分期", iconKey: "sleep_staging"),
            new("review.spikenet2_ied", "AI 癫痫样放电检测", "事件检测", "基于 SpikeNet2 的离线疑似癫痫样放电候选筛查与人工复核（非临床诊断）", vm.OpenSpikeNet2AnalysisCommand, menuTitle: "AI 癫痫样放电检测 (SpikeNet2)", glyph: "\uE9D2", defaultPinned: false, keywords: "spikenet2 ied spike 癫痫 异常放电", iconKey: "spikenet2_ied"),
        };

        var presets = new List<SessionToolbarPreset>
        {
            new("默认精简", "保留常用波形控制、频谱、预处理与功能连接", tools.Where(t => t.DefaultPinned).Select(t => t.Id).ToArray()),
            new("频谱科研", "聚焦预处理、PSD/RBP/STFT、自定义频段与关键脑指标", ["review.preprocessing", "review.rbp", "review.psd", "review.spectral_values", "review.custom_freq", "review.stft", "review.faa", "review.iapf", "review.cortical_hai", "review.export"]),
            new("全量展开", "固定全部可用分析算法与回溯工具", tools.Select(t => t.Id).ToArray()),
        };

        var controller = new SessionToolbarController(
            "review",
            tools,
            presets,
            pinnedIdMigrations: new Dictionary<string, string>(StringComparer.Ordinal)
            {
                ["review.events"] = "review.waveform_overview",
            });
        void SyncStates()
        {
            SetActive(controller, "review.rbp", vm.IsRbpSlotOpen);
            SetActive(controller, "review.psd", vm.IsPsdSlotOpen);
            SetActive(controller, "review.spectral_values", vm.IsSpectralValuesSlotOpen);
            SetActive(controller, "review.custom_freq", vm.IsCustomFrequencySlotOpen);
            SetActive(controller, "review.stft", vm.IsStftSlotOpen);
            SetActive(controller, "review.specparam", vm.IsSpecparamSlotOpen);
            SetActive(controller, "review.entropy", vm.IsEntropySlotOpen);
            SetActive(controller, "review.pac", vm.IsPacSlotOpen);
            SetActive(controller, "review.faa", vm.IsFaaSlotOpen);
            SetActive(controller, "review.iapf", vm.IsIapfSlotOpen);
            SetActive(controller, "review.theta_beta", vm.IsThetaBetaSlotOpen);
            SetActive(controller, "review.brainbeat", vm.IsBrainbeatSlotOpen);
            SetActive(controller, "review.brainbeat_ind", vm.IsIndividualizedBrainbeatSlotOpen);
            SetActive(controller, "review.connectivity", vm.IsConnectivitySlotOpen);
            SetActive(controller, "review.dynamic_connectivity", vm.IsDynamicConnectivitySlotOpen);
            SetActive(controller, "review.envelope_cap", vm.IsEnvelopeCapSlotOpen);
            SetActive(controller, "review.gaussian_hmm", vm.IsGaussianHmmSlotOpen);
            SetActive(controller, "review.source_localization", vm.IsSourceLocalizationSlotOpen);
            SetActive(controller, "review.microstates", vm.IsMicrostatesSlotOpen);
            SetActive(controller, "review.sleep_staging", vm.IsSleepStagingSlotOpen);
            SetActive(controller, "review.spikenet2_ied", vm.IsSpikeNet2SlotOpen);
            SetActive(controller, "review.preprocessing", vm.Preprocessing.HasAnyActivePreprocessing);
            SetActive(controller, "review.point_line", view.IsPointLineModeEnabled);
            SetActive(controller, "review.waveform_overview", view.IsWaveformOverviewOpen);
            SetActive(controller, "review.data_info", view.IsDataInfoOpen);
            if (controller.FindTool("review.export") is { } exportTool)
                exportTool.Title = vm.SignalExportButtonText;
        }

        SyncStates();
        PropertyChangedEventHandler vmHandler = (_, _) => SyncStates();
        PropertyChangedEventHandler prepHandler = (_, _) => SyncStates();
        EventHandler overviewHandler = (_, _) => SyncStates();
        vm.PropertyChanged += vmHandler;
        vm.Preprocessing.PropertyChanged += prepHandler;
        view.OverviewWindowStateChanged += overviewHandler;
        return (controller, new ActionDisposable(() =>
        {
            vm.PropertyChanged -= vmHandler;
            vm.Preprocessing.PropertyChanged -= prepHandler;
            view.OverviewWindowStateChanged -= overviewHandler;
        }));
    }

    private static void SetActive(SessionToolbarController controller, string id, bool active)
    {
        if (controller.FindTool(id) is { } item) item.IsActive = active;
    }

    private sealed class ActionDisposable(Action dispose) : IDisposable
    {
        public void Dispose() => dispose();
    }
}
