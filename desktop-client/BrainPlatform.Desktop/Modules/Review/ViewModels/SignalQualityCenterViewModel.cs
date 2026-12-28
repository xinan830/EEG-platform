using System.Collections.ObjectModel;
using System.Globalization;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Quality;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record SignalQualityHighHzOption(double Value, string Label);

public sealed record SignalQualityChannelRow(
    string Channel,
    string Role,
    string RawCoverage,
    string EffectiveCoverage,
    string EffectiveDuration,
    string RawLineNoise,
    string ProcLineNoise,
    string DeltaLineNoise,
    string CommonValidSamples,
    string StatusNote,
    string PtpComparison = "—",
    string Durations = "",
    string RmsComparison = "",
    string CommonLine = "",
    string DetailTooltip = "");

public sealed record SignalQualityHeatmapCell(
    string Channel,
    int WindowIndex,
    double StartS,
    double EndS,
    string Label,
    string FlagsText,
    string FillHex,
    string Tooltip,
    SignalQualityWindowCellDto? Window = null)
{
    public string Interval => $"{StartS:0.###}–{EndS:0.###} s";
}

public sealed partial class SignalQualityCenterViewModel : ObservableObject, IDisposable
{
    private readonly ISignalQualityClient? client;
    private readonly string recordingId;
    private readonly Func<OfflinePreprocessingConfigPayload?> preprocessingProvider;
    private readonly Func<string?> montageIdProvider;
    private readonly Func<(double StartS, double EndS)> rangeProvider;

    private readonly Func<bool> current;
    private string? snapshot;
    private bool disposed;
    private CancellationTokenSource? activeCts;
    private SignalQualityAssessResponse? response;
    private bool isBusy;
    private string statusText = "就绪。点击“运行质量评估”获取未陷波原始质量与处理后对照。";
    private string conditionBanner = "未评估";
    private string recordingMetaSummary = string.Empty;
    private string provenanceTooltip = string.Empty;
    private string interpretationNotice = "原始指标基于未陷波/未带通信号；50 Hz 陷波、拒收或插值仅反映处理影响。疑似提示不自动剔除。";
    private double selectedHighHz = 70.0;
    private double? selectedNotchHz = 50.0;
    private string? selectedChannel;
    private IReadOnlyList<string> heatmapChannels = [];
    private double heatmapStartS;
    private double heatmapEndS;
    private int heatmapRevision;

    private string kpiCoverageValue = "—";
    private string kpiCoverageSubtext = string.Empty;
    private string kpiLineNoiseValue = "—";
    private string kpiLineNoiseSubtext = string.Empty;
    private string kpiPtpValue = "—";
    private string kpiPtpSubtext = string.Empty;
    private string kpiHintsValue = "—";
    private string kpiHintsSubtext = string.Empty;

    public SignalQualityCenterViewModel(
        ISignalQualityClient? client,
        string recordingId,
        Func<(double StartS, double EndS)> rangeProvider,
        Func<string?> montageIdProvider,
        Func<OfflinePreprocessingConfigPayload?> preprocessingProvider,
        Func<bool>? current = null)
    {
        this.current = current ?? (() => true);
        this.client = client;
        this.recordingId = recordingId;
        this.rangeProvider = rangeProvider;
        this.montageIdProvider = montageIdProvider;
        this.preprocessingProvider = preprocessingProvider;
    }

    public ObservableCollection<SignalQualityChannelRow> ChannelRows { get; } = [];
    public IReadOnlyList<SignalQualityHeatmapCell> HeatmapCells { get; private set; } = [];
    public IReadOnlyList<double> HighHzOptions { get; } = [70.0, 50.0, 40.0];
    public IReadOnlyList<SignalQualityHighHzOption> HighHzOptionItems { get; } =
    [
        new(70.0, "70 Hz（推荐，可测工频）"),
        new(50.0, "50 Hz（截断50Hz旁带）"),
        new(40.0, "40 Hz（截断50Hz旁带）"),
    ];

    public event Action<double>? SeekRequested;

    public SignalQualityAssessResponse? Response => CanExport ? response : null;
    public bool IsBusy
    {
        get => isBusy;
        private set
        {
            if (!SetProperty(ref isBusy, value)) return;
            RaisePropertyChanged(nameof(CanExport));
            RaisePropertyChanged(nameof(ShowEmptyState));
        }
    }
    public bool HasResult => response is not null && ChannelRows.Count > 0;
    public bool ShowEmptyState => !IsBusy && !HasResult;
    public bool CanExport => response is not null && !isBusy && MatchesInputs();
    public string StatusText { get => statusText; private set => SetProperty(ref statusText, value); }
    public string ConditionBanner { get => conditionBanner; private set => SetProperty(ref conditionBanner, value); }
    public string RecordingMetaSummary { get => recordingMetaSummary; private set => SetProperty(ref recordingMetaSummary, value); }
    public string ProvenanceTooltip { get => provenanceTooltip; private set => SetProperty(ref provenanceTooltip, value); }
    public string InterpretationNotice { get => interpretationNotice; private set => SetProperty(ref interpretationNotice, value); }
    public double SelectedHighHz { get => selectedHighHz; set { if (SetProperty(ref selectedHighHz, value)) Invalidate(); } }
    public double? SelectedNotchHz { get => selectedNotchHz; set { if (SetProperty(ref selectedNotchHz, value)) Invalidate(); } }
    public string? SelectedChannel { get => selectedChannel; set { if (value is null && response is not null) return; if (SetProperty(ref selectedChannel, value)) ChooseChannel(); } }
    public IReadOnlyList<string> HeatmapChannels { get => heatmapChannels; private set => SetProperty(ref heatmapChannels, value); }
    public double HeatmapStartS { get => heatmapStartS; private set => SetProperty(ref heatmapStartS, value); }
    public double HeatmapEndS { get => heatmapEndS; private set => SetProperty(ref heatmapEndS, value); }
    public int HeatmapRevision { get => heatmapRevision; private set => SetProperty(ref heatmapRevision, value); }

    public string KpiCoverageValue { get => kpiCoverageValue; private set => SetProperty(ref kpiCoverageValue, value); }
    public string KpiCoverageSubtext { get => kpiCoverageSubtext; private set => SetProperty(ref kpiCoverageSubtext, value); }
    public string KpiLineNoiseValue { get => kpiLineNoiseValue; private set => SetProperty(ref kpiLineNoiseValue, value); }
    public string KpiLineNoiseSubtext { get => kpiLineNoiseSubtext; private set => SetProperty(ref kpiLineNoiseSubtext, value); }
    public string KpiPtpValue { get => kpiPtpValue; private set => SetProperty(ref kpiPtpValue, value); }
    public string KpiPtpSubtext { get => kpiPtpSubtext; private set => SetProperty(ref kpiPtpSubtext, value); }
    public string KpiHintsValue { get => kpiHintsValue; private set => SetProperty(ref kpiHintsValue, value); }
    public string KpiHintsSubtext { get => kpiHintsSubtext; private set => SetProperty(ref kpiHintsSubtext, value); }

    private SignalQualityAssessRequest Capture()
    {
        if (disposed || !current()) throw new InvalidOperationException("录音已切换或预处理配置不可用。");
        var (start, end) = rangeProvider();
        if (!double.IsFinite(start) || !double.IsFinite(end) || start < 0 || end <= start)
            throw new InvalidOperationException("评估时间范围无效。");
        return new(start, end, montageIdProvider(), HighHz: selectedHighHz,
            NotchHz: selectedNotchHz, Preprocessing: preprocessingProvider());
    }

    private bool MatchesInputs()
    {
        if (snapshot is null || disposed) return false;
        try { return snapshot == JsonSerializer.Serialize(Capture()); }
        catch (Exception) { return false; }
    }

    public void CheckInputs()
    {
        if (snapshot is not null && !MatchesInputs()) Invalidate();
    }

    private void Invalidate(string message = "输入已改变，请重新评估。")
    {
        var pending = activeCts;
        activeCts = null;
        snapshot = null;
        response = null;
        IsBusy = false;
        ClearPresentation();
        ChannelRows.Clear();
        HeatmapChannels = [];
        HeatmapStartS = 0;
        HeatmapEndS = 0;
        HeatmapRevision++;
        SelectedChannel = null;
        ConditionBanner = "未评估";
        RecordingMetaSummary = string.Empty;
        ProvenanceTooltip = string.Empty;
        ResetKpis();
        StatusText = message;
        RaisePropertyChanged(nameof(Response));
        RaisePropertyChanged(nameof(CanExport));
        RaisePropertyChanged(nameof(HasResult));
        RaisePropertyChanged(nameof(ShowEmptyState));
        pending?.Cancel();
    }

    private void ResetKpis()
    {
        KpiCoverageValue = "—"; KpiCoverageSubtext = string.Empty;
        KpiLineNoiseValue = "—"; KpiLineNoiseSubtext = string.Empty;
        KpiPtpValue = "—"; KpiPtpSubtext = string.Empty;
        KpiHintsValue = "—"; KpiHintsSubtext = string.Empty;
    }

    public void Dispose()
    {
        if (disposed) return;
        disposed = true;
        SeekRequested = null;
        Invalidate("已关闭。");
    }

    public async Task AssessAsync(CancellationToken cancellationToken = default)
    {
        if (disposed) return;
        Invalidate("正在计算原始与处理后质量指标…");
        if (client is null)
        {
            StatusText = "当前未连接后端质量评估服务。";
            return;
        }
        using var cts = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        activeCts = cts;
        IsBusy = true;
        try
        {
            var request = Capture();
            snapshot = JsonSerializer.Serialize(request);
            var result = await client.AssessSignalQualityAsync(recordingId, request, cts.Token);
            if (!ReferenceEquals(activeCts, cts)) return;
            cts.Token.ThrowIfCancellationRequested();
            if (!MatchesInputs()) { Invalidate(); return; }
            if (result.RecordingId != recordingId) throw new InvalidOperationException("返回录音与请求不一致。");
            response = result;
            ApplyResponse(result);
            Present(result, request);
            RaisePropertyChanged(nameof(HasResult));
            RaisePropertyChanged(nameof(ShowEmptyState));
        }
        catch (Exception ex)
        {
            if (ReferenceEquals(activeCts, cts))
                Invalidate(ex is OperationCanceledException ? "质量评估已取消。" : $"质量评估失败：{ex.Message}");
        }
        finally
        {
            if (ReferenceEquals(activeCts, cts))
            {
                activeCts = null;
                IsBusy = false;
                RaisePropertyChanged(nameof(Response));
            }
        }
    }

    public void SelectCell(SignalQualityHeatmapCell cell)
    {
        CheckInputs();
        if (CanExport && HeatmapCells.Any(c => ReferenceEquals(c, cell)))
        {
            SelectedChannel = cell.Channel;
            SelectedWindow = cell;
            SeekRequested?.Invoke(cell.StartS);
            StatusText = string.Create(CultureInfo.InvariantCulture, $"已定位至原始波形：{cell.Channel} · {cell.StartS:F2}–{cell.EndS:F2} s");
        }
    }

    private void ApplyResponse(SignalQualityAssessResponse result)
    {
        InterpretationNotice = result.InterpretationNotice;
        RecordingMetaSummary = string.Create(
            CultureInfo.InvariantCulture,
            $"{result.EffectiveStartS:F2}–{result.EffectiveEndS:F2} s · {result.SfreqHz:F0} Hz · {result.ChannelNames.Count} 导");
        ProvenanceTooltip = $"匿名键：{result.RecordingKey}\n阈值版本：{result.ThresholdVersion}\n算法版本：{result.AlgorithmVersion}";
        ConditionBanner = string.Create(
            CultureInfo.InvariantCulture,
            $"匿名键 {result.RecordingKey} | 绝对窗 [{result.EffectiveStartS:F2}, {result.EffectiveEndS:F2}) s | {result.SfreqHz:F0} Hz | {result.ChannelNames.Count} 导 | 阈值 {result.ThresholdVersion}");
        ChannelRows.Clear();

        var chNames = new List<string>(result.Channels.Count);
        foreach (var ch in result.Channels)
        {
            chNames.Add(ch.Channel);
            var note = SignalQualityFormatting.BuildChannelNote(ch);
            ChannelRows.Add(new SignalQualityChannelRow(
                ch.Channel, ch.Role,
                $"{ch.RawCoverageRatio * 100.0:F1}%",
                $"{ch.EffectiveCoverageRatio * 100.0:F1}%",
                $"{ch.EffectiveDurationS:F2} s",
                ch.RawLineNoiseDb is double rDb ? $"{rDb:F2} dB" : SignalQualityFormatting.TranslateReason(ch.RawLineNoiseReason),
                ch.ProcessedLineNoiseDb is double pDb ? $"{pDb:F2} dB" : SignalQualityFormatting.TranslateReason(ch.ProcessedLineNoiseReason),
                ch.LineNoiseDeltaDb is double dDb ? $"{dDb:+0.00;-0.00;0.00} dB" : "—",
                ch.CommonValidSamples.ToString(CultureInfo.InvariantCulture),
                note,
                SignalQualityFormatting.FormatPtpComparison(ch.RawMaxPtpUv, ch.ProcessedMaxPtpUv),
                $"{ch.RawAvailableDurationS:0.##} / {ch.RejectedDurationS:0.##} / {ch.InterpolatedDurationS:0.##} / {ch.EffectiveDurationS:0.##}",
                SignalQualityFormatting.FormatPtpComparison(ch.RawRmsUv, ch.ProcessedRmsUv),
                ch.RawCommonLineNoiseDb is double paired ? $"{paired:0.00} dB" : "—",
                SignalQualityFormatting.BuildChannelDetailTooltip(ch, note)));
        }
        HeatmapChannels = chNames;
        HeatmapStartS = result.EffectiveStartS;
        HeatmapEndS = result.EffectiveEndS;
        UpdateKpis(result.Channels);
        StatusText = $"完成：{result.Channels.Count} 通道，在「时间段分析」点击色块可回看原波形。";
    }

    private void UpdateKpis(IReadOnlyList<SignalQualityChannelSummaryDto> channels)
    {
        if (channels.Count == 0) { ResetKpis(); return; }
        var medCov = SignalQualityFormatting.ComputeMedian(channels.Select(c => c.EffectiveCoverageRatio * 100.0).ToArray());
        var medRaw = SignalQualityFormatting.ComputeMedian(channels.Select(c => c.RawCoverageRatio * 100).ToArray());
        var excluded = channels.Count(c => c.IsExcludedAfterPreprocessing);
        KpiCoverageValue = medCov is double cov ? $"{cov:F1}%" : "—";
        KpiCoverageSubtext = $"原始完整率中位 {medRaw:F1}%" + (excluded > 0 ? $" · 排除 {excluded} 导" : string.Empty);

        var rawLineMed = SignalQualityFormatting.ComputeMedian(channels.Where(c => c.RawLineNoiseDb.HasValue).Select(c => c.RawLineNoiseDb!.Value).ToArray());
        var procLineMed = SignalQualityFormatting.ComputeMedian(channels.Where(c => c.ProcessedLineNoiseDb.HasValue).Select(c => c.ProcessedLineNoiseDb!.Value).ToArray());
        KpiLineNoiseValue = rawLineMed is double rl ? $"{rl:F1} dB" : "—";
        KpiLineNoiseSubtext = procLineMed is double pl
            ? string.Create(CultureInfo.InvariantCulture, $"处理后中位 {pl:F1} dB")
            : (channels.Any(c => c.ProcessedLineNoiseReason == "LOWPASS_TRUNCATES_LINE_BAND") ? "低通 <54Hz，切至70Hz可对比" : "暂无处理后工频对比");

        var rawPtpMed = SignalQualityFormatting.ComputeMedian(channels.Where(c => c.RawMaxPtpUv.HasValue).Select(c => c.RawMaxPtpUv!.Value).ToArray());
        var procPtpMed = SignalQualityFormatting.ComputeMedian(channels.Where(c => c.ProcessedMaxPtpUv.HasValue).Select(c => c.ProcessedMaxPtpUv!.Value).ToArray());
        KpiPtpValue = rawPtpMed is double rp ? $"{rp:F0} µV" : "—";
        KpiPtpSubtext = procPtpMed is double pp ? $"处理后中位 {pp:F0} µV" : "最大峰峰值中位数";

        var emgCount = channels.Count(c => c.Emg?.Flagged == true);
        var eogCount = channels.Count(c => c.Eog?.Flagged == true);
        var bridgeCount = BridgePairs(channels).Count();
        var totalFlagged = emgCount + eogCount + bridgeCount;
        KpiHintsValue = totalFlagged == 0 ? "暂无提示" : $"{totalFlagged} 项提示";
        KpiHintsSubtext = $"肌电 {emgCount} · 眼电 {eogCount} · 桥接 {bridgeCount} 对";
    }
}
