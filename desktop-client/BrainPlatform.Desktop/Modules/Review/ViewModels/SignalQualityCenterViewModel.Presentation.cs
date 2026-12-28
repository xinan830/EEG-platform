using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Quality;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record QualityScopeOption(QualityScope Value, string Title);
public sealed record QualityArtifactRow(string Channel, string Muscle, string Slow, string Eye, string Bridge, string Note);
public sealed record QualityPairRow(string Pair, string MaxR, string Before, string After, string Difference, string Distance, string Persistence);
public sealed record QualityTrace(QualityPreview Data, double StartS, double Rate);

public sealed partial class SignalQualityCenterViewModel
{
    private QualityScale metric = QualityScale.All[0];
    private QualityScopeOption scope = Raw;
    private SignalQualityHeatmapCell? selectedWindow;
    private CancellationTokenSource? previewCts;
    private string previewStatus = "";
    private QualityTrace? trace;
    private static readonly QualityScopeOption Raw = new(QualityScope.Raw, "原始");
    private static readonly QualityScopeOption After = new(QualityScope.Processed, "处理后");
    private static readonly QualityScopeOption Delta = new(QualityScope.Change, "变化 · 共同样本");
    public IReadOnlyList<QualityScale> Metrics => QualityScale.All;
    private static readonly QualityScopeOption CoverageChange = new(QualityScope.Change, "覆盖率变化");
    public IReadOnlyList<QualityScopeOption> Scopes => Metric.Metric switch
    {
        QualityMetric.Reject => [After],
        QualityMetric.Coverage => [Raw, After, CoverageChange],
        _ => Metric.Limit.HasValue ? [Raw, After, Delta] : [Raw, After],
    };

    public QualityScale Metric
    {
        get => metric;
        set
        {
            if (value is null || !SetProperty(ref metric, value)) return;
            scope = Scopes.FirstOrDefault(x => x.Value == scope.Value) ?? Scopes[0];
            RaisePropertyChanged(nameof(Scopes));
            RaisePropertyChanged(nameof(Scope));
            RefreshMatrix();
        }
    }

    public QualityScopeOption Scope
    {
        get => scope;
        set { if (value is not null && Scopes.Contains(value) && SetProperty(ref scope, value)) RefreshMatrix(); }
    }

    public bool NotchEnabled { get => SelectedNotchHz.HasValue; set => SelectedNotchHz = value ? 50 : null; }
    public IReadOnlyList<SignalQualityChannelSummaryDto> Channels => response?.Channels ?? [];
    public IReadOnlyList<QualityArtifactRow> Artifacts { get; private set; } = [];
    public IReadOnlyList<QualityPairRow> Pairs { get; private set; } = [];
    public string QualityNote { get; private set; } = "";
    public string EyeNote { get; private set; } = "";
    public string PreviewStatus { get => previewStatus; private set => SetProperty(ref previewStatus, value); }
    public bool HasTrace => Trace is not null;
    public bool PreviewPlaceholder => !HasTrace;
    public QualityTrace? Trace
    {
        get => trace;
        private set
        {
            if (!SetProperty(ref trace, value)) return;
            RaisePropertyChanged(nameof(HasTrace));
            RaisePropertyChanged(nameof(PreviewPlaceholder));
        }
    }
    public IReadOnlyList<SignalQualityHeatmapCell> Windows { get; private set; } = [];
    public SignalQualityHeatmapCell? SelectedWindow
    {
        get => selectedWindow;
        set
        {
            if (value is null || ReferenceEquals(value, selectedWindow) || !Windows.Contains(value)) return;
            selectedWindow = value;
            ResetPreview();
            RaisePropertyChanged(nameof(SelectedWindow));
            RaisePropertyChanged(nameof(WindowInfo));
        }
    }
    public string WindowInfo => SelectedWindow is { Window: { } w } cell
        ? $"{cell.Channel}   {cell.Interval}   ·   {Scope.Title} {Metric.Title}  {Metric.Describe(w, Scope.Value)}   ·   共同有效 {w.CommonValidSamples} 点"
        : "请在时间段分析中选择窗口";
    public bool IsChange => Scope.Value == QualityScope.Change;
    public string[] Swatches => IsChange ? QualityScale.Changes : QualityScale.Levels;
    public string[] MapSwatches => QualityScale.Levels;
    public QualityScale DisplayScale { get; private set; } = QualityScale.All[0];
    public string MapLegend => $"{DisplayScale.Low}  至  {DisplayScale.High} {Metric.Unit}   ·   由浅到深";
    public string Legend => IsChange
        ? $"−{DisplayScale.Limit}  至  +{DisplayScale.Limit} {(Metric.Metric == QualityMetric.Coverage ? "个百分点" : Metric.Unit)}   ·   处理后 − 原始"
        : $"{DisplayScale.Low}  至  {DisplayScale.High} {Metric.Unit}   ·   由浅到深";
    public string Guidance => Metric.Metric switch
    {
        QualityMetric.Line => "50 Hz 相对邻频的强度，超过 6 dB 提示复核。处理后仅使用前后共同完整窗；低通低于 54 Hz 时不可比。",
        QualityMetric.Peak => "概览显示各通道的最大窗峰峰值。单窗超过 150 µV 可回看波形。",
        QualityMetric.Rms => "均方根包含直流偏移，原始值可能较大。整体与逐窗各自计算，变化只用前后共同有效样本。",
        QualityMetric.Flat => "标准差小于 0.5 µV 的窗口记为平直。概览为平直窗占比，热图为否 / 是。",
        QualityMetric.Missing => "原始缺失指非有限样本；处理后缺失不含主动拒收的样本。",
        QualityMetric.Reject => "仅处理后适用。拒收占比按原始可用且落入拒收区间的点计，重叠只计一次。",
        _ => "原始为完整率，处理后为有效覆盖率，分母均为选区样本数。插值点单独记录。",
    };

    private void ChooseChannel()
    {
        var index = selectedWindow?.WindowIndex;
        Windows = HeatmapCells.Where(c => c.Channel == SelectedChannel).ToArray();
        selectedWindow = null;
        RaisePropertyChanged(nameof(Windows));
        SelectedWindow = Windows.FirstOrDefault(w => w.WindowIndex == index) ?? Windows.FirstOrDefault();
        if (selectedWindow is null)
        {
            ResetPreview();
            RaisePropertyChanged(nameof(SelectedWindow));
            RaisePropertyChanged(nameof(WindowInfo));
        }
    }

    private void RefreshMatrix()
    {
        DisplayScale = metric.Fit(Channels);
        RaisePropertyChanged(nameof(DisplayScale));
        var cells = new List<SignalQualityHeatmapCell>();
        foreach (var ch in Channels)
        foreach (var w in ch.Windows)
        {
            var label = w.Flags.Count == 0 ? "暂无提示" : SignalQualityFormatting.TranslateFlag(w.Flags[0]);
            cells.Add(new(ch.Channel, w.WindowIndex, w.StartS, w.EndS, label, string.Join(",", w.Flags),
                DisplayScale.Color(metric.Value(w, scope.Value), IsChange),
                $"{scope.Title} {metric.Title}：{metric.Describe(w, scope.Value)}\n" + SignalQualityFormatting.BuildCellTooltip(ch.Channel, w), w));
        }
        HeatmapCells = cells;
        RaisePropertyChanged(nameof(HeatmapCells));
        HeatmapRevision++;
        if (SelectedChannel is null) SelectedChannel = Channels.FirstOrDefault()?.Channel;
        else ChooseChannel();
        foreach (var key in new[] { nameof(Swatches), nameof(Legend), nameof(MapLegend), nameof(Guidance), nameof(IsChange) })
            RaisePropertyChanged(key);
    }

    private static IEnumerable<SignalQualityChannelSummaryDto> BridgePairs(IReadOnlyList<SignalQualityChannelSummaryDto> channels) =>
        channels.Where(c => c.Bridging is { Flagged: true, Partner: not null })
            .DistinctBy(c => string.CompareOrdinal(c.Channel, c.Bridging!.Partner) < 0
                ? (c.Channel, c.Bridging.Partner) : (c.Bridging.Partner!, (string?)c.Channel));

    private static string Number(double? n, string format = "0.000") => n?.ToString(format) ?? "—";
    private static string Ratio(QualityHint? h) => h?.Value is double x
        ? $"{x:P1}" + (h.Flagged ? "  ·  复核" : "") : SignalQualityFormatting.TranslateReason(h?.UnavailableReason);
    private static string Policy(string? key) => key switch
    {
        "exclude" => "排除", "interpolate" => "插值", "reject" => "拒收", "annotate" => "仅标记",
        "none" or "off" or null => "关", "ica_infomax" => "ICA", "eog_regression" => "眼电回归", "ssp_eog" => "眼电 SSP", _ => key
    };

    private void Present(SignalQualityAssessResponse result, SignalQualityAssessRequest request)
    {
        var p = request.Preprocessing;
        var notch = request.NotchHz is double hz ? $"{hz} Hz" : "关";
        ConditionBanner = $"{result.Reference}   ·   {request.LowHz}–{request.HighHz} Hz   ·   陷波 {notch}   ·   坏道 {Policy(p?.BadChannels.Policy)}   ·   坏段 {Policy(p?.ArtifactRejection.Policy)}   ·   伪迹去除 {Policy(p?.ArtifactRemoval.Method)}   ·   {result.WindowS} s 窗 / {result.StepS} s 步";
        ProvenanceTooltip += $"\n标记坏道：{string.Join("、", p?.BadChannels.Channels ?? [])}  峰峰值：{Number(p?.ArtifactRejection.PeakToPeakUv, "0.##")} µV" +
            $"  肌电 Z：{Number(p?.ArtifactRejection.MuscleZScoreThreshold, "0.##")}  ICA 排除成分：{string.Join("、", p?.ArtifactRemoval.IcaExcludeComponents ?? [])}";
        var missing = Channels.Count(c => c.MapCoordinates is not { Length: 2 });
        var flagged = Channels.Where(c => c.Windows.Any(w => w.Flags.Count > 0)
            || c.Emg?.Flagged == true || c.Eog?.Flagged == true || c.Bridging?.Flagged == true).Select(c => c.Channel).ToList();
        QualityNote = flagged.Count == 0 ? "未触发可用指标的提示。" :
            $"建议回看 {flagged.Count} 导：{string.Join("、", flagged.Take(6))}{(flagged.Count > 6 ? " 等" : "")}。";
        if (flagged.Count > 6)
        {
            var line = Channels.Count(c => c.Windows.Any(w => w.Flags.Contains("line_noise_50hz")));
            var peak = Channels.Count(c => c.Windows.Any(w => w.Flags.Contains("ptp_anomaly")));
            QualityNote = $"建议回看 {flagged.Count} 导，其中工频偏高 {line} 导，幅值偏大 {peak} 导。";
        }
        QualityNote += $"  排除 {Channels.Count(c => c.IsExcludedAfterPreprocessing)} 导，插值 {Channels.Count(c => c.IsInterpolated)} 导。";
        if (missing > 0) QualityNote += $"  {missing} 导无可靠位置，仅列入表格。";
        EyeNote = result.HasDedicatedEog ? $"独立眼电：{Channels.FirstOrDefault()?.Eog?.ReferenceChannel}，r 为原始信号相关性。"
            : "无独立眼电通道，低频占比高也可能来自脑电慢波。";
        Artifacts = Channels.Select(c => new QualityArtifactRow(c.Channel, Ratio(c.Emg), Ratio(c.Eog),
            Number(c.Eog?.ReferenceR), Number(c.Bridging?.MaxR), SignalQualityFormatting.BuildChannelNote(c))).ToArray();
        Pairs = BridgePairs(Channels).Select(c =>
        {
            var h = c.Bridging!;
            return new QualityPairRow($"{c.Channel} ↔ {h.Partner}", Number(h.MaxR, "0.0000"), Number(h.CommonRawR, "0.0000"),
                Number(h.ProcessedR, "0.0000"), Number(h.DifferenceStdUv, "0.##"), Number(h.TemplateDistanceMm, "0.#"), Number(h.PersistentRatio, "P1"));
        }).ToArray();
        NotifyPresentation();
        RefreshMatrix();
    }

    private void NotifyPresentation()
    {
        foreach (var name in new[] { nameof(Channels), nameof(QualityNote), nameof(EyeNote), nameof(Artifacts), nameof(Pairs) })
            RaisePropertyChanged(name);
    }

    private void ClearPresentation()
    {
        HeatmapCells = [];
        RaisePropertyChanged(nameof(HeatmapCells));
        Artifacts = [];
        Pairs = [];
        QualityNote = EyeNote = "";
        SelectedChannel = null;
        ResetPreview();
        NotifyPresentation();
    }

    public void Cancel() => Invalidate("评估已取消。");

    private void ResetPreview()
    {
        var old = previewCts;
        previewCts = null;
        old?.Cancel();
        Trace = null;
        PreviewStatus = "选定通道和时间窗后，点击「读取对照」。";
    }

    public async Task ReadPreviewAsync()
    {
        CheckInputs();
        if (client is null || Response is not { } source || SelectedWindow is not { Window: { } w } cell) return;
        ResetPreview();
        using var cts = new CancellationTokenSource();
        previewCts = cts;
        PreviewStatus = "正在读取选窗波形…";
        try
        {
            var req = Capture() with { StartS = cell.StartS, EndS = cell.EndS, PreviewChannel = cell.Channel };
            var res = await client.AssessSignalQualityAsync(recordingId, req, cts.Token);
            CheckInputs();
            if (cts != previewCts || source != response || !ReferenceEquals(cell, SelectedWindow)) return;
            if (res.RecordingId != recordingId || res.RecordingKey != source.RecordingKey || res.SfreqHz != source.SfreqHz ||
                res.StartSample != w.StartSample || res.EndSample != w.EndSample || res.Preview is not { } data ||
                data.Channel != cell.Channel || data.RawUv.Length != w.EndSample - w.StartSample ||
                data.RawUv.Length != data.ProcessedUv.Length || data.FreqHz.Length != data.RawPsdUv2Hz.Length ||
                data.FreqHz.Length != data.ProcessedPsdUv2Hz.Length)
                throw new InvalidOperationException("复核数据与所选通道或时间不一致。");
            Trace = new(data, res.EffectiveStartS, res.SfreqHz);
            PreviewStatus = data.SpectrumReason is null ? "频谱仅使用共同完整的 2 秒窗，重叠 50%。"
                : $"频谱不可比较：{SignalQualityFormatting.TranslateReason(data.SpectrumReason)}";
        }
        catch (Exception ex)
        {
            if (cts == previewCts) PreviewStatus = $"读取失败：{ex.Message}";
        }
        finally { if (cts == previewCts) previewCts = null; }
    }
}
