using System.ComponentModel;
using BrainPlatform.Desktop.Shared.Controls.Toolbar;

namespace BrainPlatform.Desktop.Modules.Acquisition.Views;

internal static class AcquisitionSessionToolbarFactory
{
    public static (SessionToolbarController Controller, IDisposable Subscription) Create(
        AcquisitionWorkspaceView view,
        DesktopWorkspaceViewModel workspace)
    {
        var acq = workspace.Acquisition;
        var live = acq.LiveAnalysis;
        var tools = new List<SessionToolItem>
        {
            new("acq.back", "返回项目", "文件", "结束或返回项目列表", new RelayCommand(view.RequestBack), glyph: "\uE72B", keywords: "back return", iconKey: "back"),
            new("acq.data_info", "数据信息", "文件", "查看项目与采集参数信息", acq.LiveMonitor.ToggleSettingsCommand, glyph: "\uE946", defaultPinned: true, keywords: "info settings", iconKey: "data_info"),

            new("acq.impedance", "阻抗检测", "采集控制", "结束当前会话后检测物理电极阻抗", new RelayCommand(view.RequestImpedance), glyph: "\uE9D9", defaultPinned: true, keywords: "impedance", iconKey: "impedance"),
            new("acq.start", "开始记录", "采集控制", "开始记录原始脑电数据", acq.StartRecordingCommand, glyph: "\uE768", defaultPinned: true, keywords: "start record", iconKey: "start"),
            new("acq.resume", "恢复记录", "采集控制", "恢复暂停中的脑电记录", acq.ResumeRecordingCommand, glyph: "\uE768", defaultPinned: true, keywords: "resume record", iconKey: "start"),
            new("acq.pause", "暂停记录", "采集控制", "暂停记录（实时波形继续更新）", acq.PauseRecordingCommand, glyph: "\uE769", defaultPinned: true, keywords: "pause", iconKey: "pause"),
            new("acq.stop", "完成记录", "采集控制", "完成记录并保存会话", new RelayCommand(view.RequestFinishRecording), glyph: "\uE71A", defaultPinned: true, keywords: "stop finish save", iconKey: "stop"),

            new("acq.rbp", "RBP 算法", "实时频谱", "实时相对频段功率趋势", live.OpenRbpCommand, defaultPinned: true, keywords: "rbp", iconKey: "rbp"),
            new("acq.psd", "PSD", "实时频谱", "实时功率谱密度", live.OpenPsdCommand, menuTitle: "PSD 功率谱密度", defaultPinned: true, keywords: "psd", iconKey: "psd"),
            new("acq.stft", "STFT 时频", "实时频谱", "实时短时傅里叶时频图", live.OpenStftCommand, defaultPinned: true, keywords: "stft", iconKey: "stft"),

            new("acq.iapf", "IAPF", "实时指标", "实时个体 Alpha 谱拟合", live.OpenIapfCommand, menuTitle: "个体 Alpha 峰频 (IAPF)", defaultPinned: true, keywords: "iapf", iconKey: "iapf"),
            new("acq.faa", "FAA", "实时指标", "实时额叶 Alpha 不对称性", live.OpenFaaCommand, menuTitle: "额叶 Alpha 不对称 (FAA)", keywords: "faa", iconKey: "faa"),
            new("acq.theta_beta", "Theta/Beta", "实时指标", "实时 Theta/Beta 比值趋势", live.OpenThetaBetaCommand, keywords: "theta beta", iconKey: "theta_beta"),
            new("acq.brainbeat", "BrainBeat", "实时指标", "实时经典 BrainBeat 趋势", live.OpenBrainbeatCommand, keywords: "brainbeat", iconKey: "brainbeat"),
            new("acq.cortical_hai", "1/f · HAI", "实时指标", "实时皮质与快慢波分析", live.OpenCorticalHaiCommand, glyph: "\uE9D2", keywords: "1/f hai", iconKey: "cortical_hai"),
            new("acq.meditation", "冥想反馈", "实时指标", "放松度、空间分布、节律稳定性与综合分", live.OpenMeditationCommand, glyph: "\uE734", keywords: "meditation", iconKey: "meditation"),
            new("acq.brainbeat_ind", "个体化脑负荷", "实时指标", "原始谱与去 1/f 残差谱", live.OpenIndividualizedBrainbeatCommand, glyph: "\uE9D2", keywords: "individualized brainbeat", iconKey: "brainbeat_ind"),
            new("acq.fatigue", "疲劳度比", "实时指标", "Fz / Pz / Oz 个体化 θ/β 比", live.OpenFatigueCommand, glyph: "\uE945", keywords: "fatigue", iconKey: "fatigue"),
        };

        var presets = new List<SessionToolbarPreset>
        {
            new("默认精简", "采集控制、实时 RBP/PSD/STFT 与 IAPF", tools.Where(t => t.DefaultPinned).Select(t => t.Id).ToArray()),
            new("脑指标监控", "采集控制与情绪/疲劳/节律指标", ["acq.impedance", "acq.start", "acq.resume", "acq.pause", "acq.stop", "acq.faa", "acq.iapf", "acq.cortical_hai", "acq.meditation", "acq.fatigue", "acq.brainbeat_ind"]),
            new("全量展开", "显示全部采集控制与实时分析工具", tools.Select(t => t.Id).ToArray()),
        };

        var controller = new SessionToolbarController("acquisition", tools, presets);
        string[] liveIds = ["acq.rbp", "acq.psd", "acq.stft", "acq.iapf", "acq.faa", "acq.theta_beta", "acq.brainbeat", "acq.cortical_hai", "acq.meditation", "acq.brainbeat_ind", "acq.fatigue"];

        void SyncStates()
        {
            SetItem(controller, "acq.impedance", acq.CanStartImpedance, false, true);
            SetItem(controller, "acq.start", acq.CanStartRecording, false, !acq.LiveMonitor.IsPaused);
            SetItem(controller, "acq.resume", acq.CanResume, false, acq.LiveMonitor.IsPaused);
            SetItem(controller, "acq.pause", acq.CanPause, false, true);
            SetItem(controller, "acq.stop", acq.CanStop, false, true);
            foreach (var id in liveIds) SetItem(controller, id, live.IsInteractive, false, true);
            SetActive(controller, "acq.rbp", live.IsRbpOpen);
            SetActive(controller, "acq.psd", live.IsPsdOpen);
            SetActive(controller, "acq.stft", live.IsStftOpen);
            SetActive(controller, "acq.iapf", live.IsIapfOpen);
            SetActive(controller, "acq.theta_beta", live.IsThetaBetaOpen);
            SetActive(controller, "acq.brainbeat", live.IsBrainbeatOpen);
        }

        SyncStates();
        PropertyChangedEventHandler acqHandler = (_, _) => SyncStates();
        PropertyChangedEventHandler liveHandler = (_, _) => SyncStates();
        PropertyChangedEventHandler monHandler = (_, _) => SyncStates();
        acq.PropertyChanged += acqHandler;
        live.PropertyChanged += liveHandler;
        acq.LiveMonitor.PropertyChanged += monHandler;

        return (controller, new ActionDisposable(() =>
        {
            acq.PropertyChanged -= acqHandler;
            live.PropertyChanged -= liveHandler;
            acq.LiveMonitor.PropertyChanged -= monHandler;
        }));
    }

    private static void SetItem(SessionToolbarController c, string id, bool enabled, bool active, bool visible)
    {
        if (c.FindTool(id) is not { } item) return;
        item.IsEnabled = enabled;
        item.IsVisibleInToolbar = visible;
    }

    private static void SetActive(SessionToolbarController c, string id, bool active)
    {
        if (c.FindTool(id) is { } item) item.IsActive = active;
    }

    private sealed class ActionDisposable(Action dispose) : IDisposable
    {
        public void Dispose() => dispose();
    }
}
