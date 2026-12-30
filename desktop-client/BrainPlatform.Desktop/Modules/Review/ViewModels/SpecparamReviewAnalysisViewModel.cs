using System.Globalization;
using System.Collections.ObjectModel;
using System.Text;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record SpecparamOption<T>(T Id, string Label);

public sealed record SpecparamFreqRangeOption(string Id, string Label, double MinHz, double MaxHz);

public sealed record SpecparamMetricRow(string Name, string Value, string? ToolTip = null)
{
    public bool HasToolTip => !string.IsNullOrWhiteSpace(ToolTip);
}

public sealed record SpecparamPeakRow(
    string Band,
    string ColorHex,
    string CenterFreqText,
    string PowerText,
    string BandwidthText,
    string ReliabilityText,
    string ReliabilityBgHex,
    string ReliabilityFgHex,
    string ReliabilityToolTip);

/// <summary>Presentation state and CSV export builder for the FOOOF / specparam panel.</summary>
public sealed class SpecparamReviewAnalysisViewModel : ObservableObject
{
    private string selectedFreqRangeId = "2-40";
    private string selectedAperiodicMode = "fixed";
    private double selectedWindowSeconds = 30.0;
    private int selectedMaxPeaks = 5;
    private bool useLogFrequencyAxis;
    private bool followCursor = false;
    private string? selectedChannel;
    private readonly ResearchChannelSelection channelSelection = new();
    private bool isLoading;
    private string statusText = "打开面板或点击「重新拟合」执行 FOOOF 周期与非周期谱分解。";
    private string metadataSummaryText = "等待谱分解…";
    private string topomapSummaryText = string.Empty;
    private SpecparamAnalyzeResponse? latestResponse;
    private SpecparamChannelResultDto? activeChannelResult;
    private SpecparamTopomapDto? exponentTopomap;
    private IReadOnlyList<double> freqsHz = [];

    public IReadOnlyList<SpecparamFreqRangeOption> FreqRangeOptions { get; } =
    [
        new("2-40", "2–40 Hz (推荐)", 2.0, 40.0),
        new("3-30", "3–30 Hz (经典)", 3.0, 30.0),
        new("2-45", "2–45 Hz (宽带)", 2.0, 45.0),
    ];

    public IReadOnlyList<SpecparamOption<string>> AperiodicModeOptions { get; } =
    [
        new("fixed", "Fixed (线性 1/f)"),
        new("knee", "Knee (弯曲 1/f)"),
    ];

    public IReadOnlyList<SpecparamOption<double>> WindowDurationOptions { get; } =
    [
        new(10.0, "10 秒"),
        new(30.0, "30 秒"),
        new(60.0, "60 秒"),
        new(120.0, "120 秒"),
        new(300.0, "300 秒"),
    ];

    public IReadOnlyList<SpecparamOption<int>> MaxPeaksOptions { get; } =
    [
        new(4, "最多 4 峰"),
        new(6, "最多 6 峰"),
        new(8, "最多 8 峰"),
    ];

    public ObservableCollection<string> AvailableChannels { get; } = [];
    public ObservableCollection<SpecparamMetricRow> MetricRows { get; } = [];
    public ObservableCollection<SpecparamPeakRow> PeakRows { get; } = [];
    public ObservableCollection<string> Warnings { get; } = [];
    public bool IsUpdatingChannels => channelSelection.IsRefreshing;

    public string SelectedFreqRangeId
    {
        get => selectedFreqRangeId;
        set => SetProperty(ref selectedFreqRangeId, value);
    }

    public string SelectedAperiodicMode
    {
        get => selectedAperiodicMode;
        set => SetProperty(ref selectedAperiodicMode, value);
    }

    public double SelectedWindowSeconds
    {
        get => selectedWindowSeconds;
        set => SetProperty(ref selectedWindowSeconds, value);
    }

    public int SelectedMaxPeaks
    {
        get => selectedMaxPeaks;
        set => SetProperty(ref selectedMaxPeaks, value);
    }

    public bool UseLogFrequencyAxis
    {
        get => useLogFrequencyAxis;
        set => SetProperty(ref useLogFrequencyAxis, value);
    }

    public bool FollowCursor
    {
        get => followCursor;
        set => SetProperty(ref followCursor, value);
    }

    public string? SelectedChannel
    {
        get => selectedChannel;
        set
        {
            if (channelSelection.ShouldIgnoreTransientClear(value)) return;
            if (SetProperty(ref selectedChannel, value))
                UpdateActiveChannel();
        }
    }

    public bool IsLoading
    {
        get => isLoading;
        private set => SetProperty(ref isLoading, value);
    }

    public string StatusText
    {
        get => statusText;
        private set => SetProperty(ref statusText, value);
    }

    private bool isStale;
    public bool HasData => latestResponse is not null && ActiveChannelResult is not null;
    public bool CanExport => HasData && !isStale;
    public void MarkStale(string message) { isStale = true; StatusText = message; RaiseFlags(); }
    public bool HasWarnings => Warnings.Count > 0;
    public string WarningsText => string.Join("  |  ", Warnings);

    public string MetadataSummaryText
    {
        get => metadataSummaryText;
        private set => SetProperty(ref metadataSummaryText, value);
    }

    public string TopomapSummaryText
    {
        get => topomapSummaryText;
        private set => SetProperty(ref topomapSummaryText, value);
    }

    public IReadOnlyList<double> FreqsHz
    {
        get => freqsHz;
        private set => SetProperty(ref freqsHz, value);
    }

    public SpecparamChannelResultDto? ActiveChannelResult
    {
        get => activeChannelResult;
        private set => SetProperty(ref activeChannelResult, value);
    }

    public SpecparamTopomapDto? ExponentTopomap
    {
        get => exponentTopomap;
        private set => SetProperty(ref exponentTopomap, value);
    }

    public (double MinHz, double MaxHz) ResolveSelectedFreqBounds()
    {
        var opt = FreqRangeOptions.FirstOrDefault(o => o.Id == SelectedFreqRangeId) ?? FreqRangeOptions[0];
        return (opt.MinHz, opt.MaxHz);
    }

    public void SetLoadingStatus(string message)
    {
        IsLoading = !string.IsNullOrEmpty(message);
        StatusText = message;
    }

    public void Clear(string reason)
    {
        isStale = false;
        latestResponse = null;
        IsLoading = false;
        StatusText = reason;
        MetadataSummaryText = reason;
        TopomapSummaryText = string.Empty;
        FreqsHz = [];
        ActiveChannelResult = null;
        ExponentTopomap = null;
        channelSelection.Clear(AvailableChannels);
        selectedChannel = null;
        RaisePropertyChanged(nameof(SelectedChannel));
        MetricRows.Clear();
        PeakRows.Clear();
        Warnings.Clear();
        RaiseFlags();
    }

    public void ApplyResponse(SpecparamAnalyzeResponse response)
    {
        isStale = false;
        latestResponse = response;
        IsLoading = false;
        StatusText = string.Empty;
        FreqsHz = response.FreqsHz;
        ExponentTopomap = response.ExponentTopomap;

        var preferredChannel = response.Channels.FirstOrDefault(c => c.Success)?.Channel;
        selectedChannel = channelSelection.ReplaceOptions(
            AvailableChannels, response.ChannelNames, SelectedChannel, preferredChannel);
        RaisePropertyChanged(nameof(SelectedChannel));

        Warnings.Clear();
        foreach (var w in response.Warnings) Warnings.Add(w);

        var effDuration = response.EffectiveDurationSeconds > 0
            ? $"有效 {response.EffectiveDurationSeconds:F1}s" : "有效时长未报告";
        MetadataSummaryText =
            $"{response.ChannelNames.Count} 导 | {effDuration} | " +
            $"{response.FreqMinHz:0.####}–{response.FreqMaxHz:0.####} Hz ({response.AperiodicMode}) | " +
            $"清洁 Welch 段 {response.CleanSegmentCount}/{response.TotalSegmentCount}";

        TopomapSummaryText = response.ExponentTopomap.Available
            ? $"均值 {response.ExponentTopomap.MeanExponent:F2} · 覆盖 {response.ExponentTopomap.SpatialCoverageRatio * 100.0:F0}%"
            : response.ExponentTopomap.UnavailableReason ?? "空间坐标或质量门禁未满足";

        UpdateActiveChannel();
        if (ActiveChannelResult is null)
            StatusText = $"所选通道“{SelectedChannel}”不在本次 FOOOF 结果中；已保留选择，请检查导联映射。";
        RaiseFlags();
    }

    public string? BuildCsvContent()
    {
        if (latestResponse is not { } res) return null;
        static string Number(double? value, string format = "F6") => value?.ToString(format, CultureInfo.InvariantCulture) ?? "";
        var sb = new StringBuilder();
        sb.AppendLine($"# algorithm={res.AlgorithmVersion},input_digest={res.Provenance?.GetValueOrDefault("input_digest")}");
        if (res.Provenance is { Count: > 0 }) sb.AppendLine($"# provenance_json={EscapeCsv(System.Text.Json.JsonSerializer.Serialize(res.Provenance))}");
        sb.AppendLine("Channel,Success,Offset,Exponent,ExponentCILow,ExponentCIHigh,Knee,KneeFreqHz,RSquared,MAE,SignalQuality,AperiodicQuality,PeriodicQuality,ModelQuality,QualityStatus,ReliablePeakCount,TransientPeakCount,PeakCount,AlgorithmVersion,PeaksSummary,EffectiveDurationSeconds,RequestedFreqMinHz,RequestedFreqMaxHz,EffectiveFreqMinHz,EffectiveFreqMaxHz,ValidSubwindowCount,QualityFlags,SpatialCoverageRatio,ExponentIntervalMethod,AperiodicMode");
        foreach (var ch in res.Channels)
        {
            var peaksSummary = string.Join("; ", ch.Peaks.Select(p =>
                FormattableString.Invariant($"{p.Band}:{p.CenterFreqHz:F2}Hz(PW={p.PowerLog10:F3},BW={p.BandwidthHz:F2},PRR={p.PeakToResidualRatio:F2},Pres={p.PeakPresenceRatio:F2},CFStd={p.CenterFrequencyStdHz:F3},Stability={p.TemporalStability:F3},{p.QualityStatus},{string.Join('|', p.QualityFlags ?? [])})")));
            sb.AppendLine(string.Join(",",
                EscapeCsv(ch.Channel),
                ch.Success ? "true" : "false",
                Number(ch.Offset, "F6"),
                Number(ch.Exponent, "F6"),
                Number(ch.ExponentCiLow, "F6"),
                Number(ch.ExponentCiHigh, "F6"),
                Number(ch.Knee, "F6"),
                Number(ch.KneeFreqHz, "F4"),
                Number(ch.RSquared, "F6"),
                Number(ch.Mae, "F6"),
                EscapeCsv(ch.SignalQuality),
                EscapeCsv(ch.AperiodicQuality),
                EscapeCsv(ch.PeriodicQuality),
                EscapeCsv(ch.ModelQuality),
                EscapeCsv(ch.QualityStatus),
                ch.ReliablePeakCount.ToString(),
                ch.TransientPeakCount.ToString(),
                ch.Peaks.Count.ToString(),
                EscapeCsv(res.AlgorithmVersion),
                EscapeCsv(peaksSummary),
                Number(res.EffectiveDurationSeconds > 0 ? res.EffectiveDurationSeconds : null),
                Number(res.RequestedFreqMinHz > 0 ? res.RequestedFreqMinHz : null),
                Number(res.RequestedFreqMaxHz > 0 ? res.RequestedFreqMaxHz : null),
                Number(res.EffectiveFreqMinHz > 0 ? res.EffectiveFreqMinHz : res.FreqMinHz),
                Number(res.EffectiveFreqMaxHz > 0 ? res.EffectiveFreqMaxHz : res.FreqMaxHz),
                ch.ValidSubwindowCount.ToString(CultureInfo.InvariantCulture),
                EscapeCsv(string.Join('|', ch.QualityFlags ?? [])),
                Number(res.ExponentTopomap.SpatialCoverageRatio),
                EscapeCsv(res.Provenance?.GetValueOrDefault("exponent_interval_method")?.ToString() ?? ""),
                EscapeCsv(res.AperiodicMode)));
        }
        return sb.ToString();
    }

    private void UpdateActiveChannel()
    {
        MetricRows.Clear();
        PeakRows.Clear();
        if (latestResponse is null)
        {
            ActiveChannelResult = null;
            RaiseFlags();
            return;
        }
        var found = latestResponse.Channels.FirstOrDefault(c =>
            string.Equals(c.Channel, SelectedChannel, StringComparison.OrdinalIgnoreCase));
        ActiveChannelResult = found;

        if (found is { Success: true })
        {
            MetricRows.Add(new("非周期指数 (Exponent)", found.Exponent is { } exp ? $"{exp:F3}" : "—"));
            if (found.ExponentCiLow is { } lo && found.ExponentCiHigh is { } hi)
                MetricRows.Add(new("指数 95% CI", $"{lo:F3} – {hi:F3}"));
            MetricRows.Add(new("非周期截距 (Offset)", found.Offset is { } off ? $"{off:F3}" : "—"));
            if (found.Knee is { } knee)
            {
                MetricRows.Add(new("膝点参数 (Knee k)", $"{knee:F3}"));
                MetricRows.Add(new("估计拐点频率 (f_knee)", found.KneeFreqHz is { } kf ? $"{kf:F2} Hz" : "不可用 / 超出频段"));
            }
            MetricRows.Add(new("拟合优度 (R²)", found.RSquared is { } r2 ? $"{r2:F4}" : "—"));
            MetricRows.Add(new("平均绝对误差 (MAE)", found.Mae is { } mae ? $"{mae:F4}" : "—"));
            MetricRows.Add(new("四层质量 (信/非/周/模)",
                $"{FormatQualityState(found.SignalQuality, compact: true).Label} / {FormatQualityState(found.AperiodicQuality, compact: true).Label} / {FormatQualityState(found.PeriodicQuality, compact: true).Label} / {FormatQualityState(found.ModelQuality, compact: true).Label}",
                "信号：有效时长与坏样本比例。\n非周期：1/f 背景拟合、指数区间与拐点可辨识性。\n周期：候选峰复现率与中心频率稳定性。\n模型：全谱拟合 R²、MAE 及是否达到峰数上限。"));

            foreach (var pk in found.Peaks)
            {
                var (label, bgHex, fgHex) = FormatQualityState(pk.QualityStatus, compact: true);
                var fullLabel = FormatQualityState(pk.QualityStatus, compact: false).Label;
                var prrText = pk.PeakToResidualRatio is { } prr ? $"峰残差比={prr:F1}" : "峰残差比=-";
                var presText = pk.PeakPresenceRatio is { } pr ? $" · 复现={pr * 100:F0}%" : "";
                var stdText = pk.CenterFrequencyStdHz is { } std ? $" · CFσ={std:F2}Hz" : "";
                var subText = $" · 子窗={pk.ValidSubwindowCount}";
                if (pk.TemporalStability is { } stability) subText += $" · 稳定性={stability:F2}";
                if (pk.QualityFlags is { Count: > 0 }) subText += " · " + DescribeFlags(pk.QualityFlags);
                PeakRows.Add(new(
                    pk.Band,
                    pk.ColorHex,
                    $"{pk.CenterFreqHz:F2} Hz",
                    $"{pk.PowerLog10:F3}",
                    $"{pk.BandwidthHz:F2} Hz",
                    label,
                    bgHex,
                    fgHex,
                    $"{fullLabel} · {prrText}{presText}{stdText}{subText}"));
            }
        }
        if (found?.QualityFlags is { Count: > 0 } flags)
            MetricRows.Add(new("质量说明", DescribeFlags(flags)));
        else if (found is { Success: false })
            MetricRows.Add(new("拟合失败", found.Reason ?? "未报告原因"));
        RaiseFlags();
    }

    private static string DescribeFlags(IEnumerable<string> flags) => string.Join("、", flags.Select(flag => flag switch
    {
        "high_bad_sample_ratio" => "坏样本比例过高",
        "short_window" => "有效时长偏短",
        "exploratory_window" => "仅供探索",
        "knee_short_duration" => "拐点分析时长偏短",
        "knee_out_of_range" => "拐点不可辨识或越界",
        "wide_exponent_ci" => "指数区间过宽",
        "exponent_ci_unavailable" => "指数区间不可用",
        "low_r_squared" => "拟合优度偏低",
        "high_mae" => "模型误差偏高",
        "high_aperiodic_residual" => "背景残差偏高",
        "hit_max_peaks" => "达到峰数上限",
        "flat_or_zero_spectrum" => "平直或零功率谱",
        "specparam_fit_failed" => "频谱拟合失败",
        "width_lower_bound" => "峰宽触及下限",
        "width_upper_bound" => "峰宽触及上限",
        "low_presence_ratio" => "复现率低",
        "unstable_center_frequency" => "中心频率不稳定",
        "insufficient_subwindows" => "有效子窗不足",
        "low_peak_to_residual_ratio" => "峰残差比低",
        _ => flag,
    }));

    private void RaiseFlags() { RaisePropertyChanged(nameof(HasData)); RaisePropertyChanged(nameof(CanExport)); RaisePropertyChanged(nameof(HasWarnings)); RaisePropertyChanged(nameof(WarningsText)); }

    private static (string Label, string BgHex, string FgHex) FormatQualityState(string? status, bool compact = false) =>
        (status ?? "unknown").Trim().ToLowerInvariant() switch
        {
            "reliable" or "valid" => (compact ? "可信" : "通过质量检查", "#DCFCE7", "#166534"),
            "transient" => (compact ? "瞬态" : "瞬态振荡", "#DBEAFE", "#1D4ED8"),
            "low_confidence" => ("低置信", "#FEF3C7", "#92400E"),
            "insufficient_data" => (compact ? "不足" : "数据不足", "#F1F5F9", "#475569"),
            "invalid" => ("无效", "#FEE2E2", "#991B1B"),
            _ => ("未评估", "#F1F5F9", "#64748B"),
        };

    private static string EscapeCsv(string value) =>
        value.IndexOfAny([',', '"', '\r', '\n']) >= 0
            ? $"\"{value.Replace("\"", "\"\"")}\""
            : value;
}
