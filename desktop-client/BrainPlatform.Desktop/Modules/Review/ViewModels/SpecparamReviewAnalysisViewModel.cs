using System.Collections.ObjectModel;
using System.Text;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record SpecparamOption<T>(T Id, string Label);

public sealed record SpecparamFreqRangeOption(string Id, string Label, double MinHz, double MaxHz);

public sealed record SpecparamMetricRow(string Name, string Value);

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
    private bool followCursor = true;
    private string? selectedChannel;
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

    public bool HasData => latestResponse is not null && ActiveChannelResult is not null;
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
        latestResponse = null;
        IsLoading = false;
        StatusText = reason;
        MetadataSummaryText = reason;
        TopomapSummaryText = string.Empty;
        FreqsHz = [];
        ActiveChannelResult = null;
        ExponentTopomap = null;
        AvailableChannels.Clear();
        MetricRows.Clear();
        PeakRows.Clear();
        Warnings.Clear();
        RaiseFlags();
    }

    public void ApplyResponse(SpecparamAnalyzeResponse response)
    {
        latestResponse = response;
        IsLoading = false;
        StatusText = string.Empty;
        FreqsHz = response.FreqsHz;
        ExponentTopomap = response.ExponentTopomap;

        AvailableChannels.Clear();
        foreach (var ch in response.ChannelNames) AvailableChannels.Add(ch);

        if (string.IsNullOrEmpty(SelectedChannel) || !response.ChannelNames.Contains(SelectedChannel, StringComparer.OrdinalIgnoreCase))
        {
            var preferred = response.Channels.FirstOrDefault(c => c.Success)?.Channel ?? response.ChannelNames.FirstOrDefault();
            selectedChannel = preferred;
            RaisePropertyChanged(nameof(SelectedChannel));
        }

        Warnings.Clear();
        foreach (var w in response.Warnings) Warnings.Add(w);

        MetadataSummaryText =
            $"{response.ChannelNames.Count} 导 | {response.ActualStartSeconds:F1}–{response.ActualEndSeconds:F1}s | " +
            $"{response.FreqMinHz:F1}–{response.FreqMaxHz:F1} Hz ({response.AperiodicMode}) | " +
            $"清洁 Welch 段 {response.CleanSegmentCount}/{response.TotalSegmentCount}";

        TopomapSummaryText = response.ExponentTopomap.Available
            ? $"均值 {response.ExponentTopomap.MeanExponent:F2} · 范围 [{response.ExponentTopomap.MinExponent:F2}, {response.ExponentTopomap.MaxExponent:F2}]"
            : response.ExponentTopomap.UnavailableReason ?? "空间坐标或质量门禁未满足";

        UpdateActiveChannel();
        RaiseFlags();
    }

    public string? BuildCsvContent()
    {
        if (latestResponse is not { } res) return null;
        var sb = new StringBuilder();
        sb.AppendLine("Channel,Success,Offset,Exponent,Knee,KneeFreqHz,RSquared,MAE,SignalQuality,AperiodicQuality,QualityStatus,ReliablePeakCount,PeakCount,PeaksSummary");
        foreach (var ch in res.Channels)
        {
            var peaksSummary = string.Join("; ", ch.Peaks.Select(p => $"{p.Band}:{p.CenterFreqHz:F2}Hz(PW={p.PowerLog10:F3},BW={p.BandwidthHz:F2},{p.QualityStatus})"));
            sb.AppendLine(string.Join(",",
                EscapeCsv(ch.Channel),
                ch.Success ? "true" : "false",
                ch.Offset?.ToString("F6") ?? "",
                ch.Exponent?.ToString("F6") ?? "",
                ch.Knee?.ToString("F6") ?? "",
                ch.KneeFreqHz?.ToString("F4") ?? "",
                ch.RSquared?.ToString("F6") ?? "",
                ch.Mae?.ToString("F6") ?? "",
                EscapeCsv(ch.SignalQuality),
                EscapeCsv(ch.AperiodicQuality),
                EscapeCsv(ch.QualityStatus),
                ch.ReliablePeakCount.ToString(),
                ch.Peaks.Count.ToString(),
                EscapeCsv(peaksSummary)));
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
            string.Equals(c.Channel, SelectedChannel, StringComparison.OrdinalIgnoreCase))
            ?? latestResponse.Channels.FirstOrDefault();
        ActiveChannelResult = found;

        if (found is { Success: true })
        {
            MetricRows.Add(new("非周期指数 (Exponent)", $"{found.Exponent:F3}"));
            MetricRows.Add(new("非周期截距 (Offset)", $"{found.Offset:F3}"));
            if (found.Knee is { } knee)
            {
                MetricRows.Add(new("膝点参数 (Knee k)", $"{knee:F3}"));
                MetricRows.Add(new("估计拐点频率 (f_knee)", found.KneeFreqHz is { } kf ? $"{kf:F2} Hz" : "不可用 / 超出频段"));
            }
            MetricRows.Add(new("拟合优度 (R²)", $"{found.RSquared:F4}"));
            MetricRows.Add(new("平均绝对误差 (MAE)", $"{found.Mae:F4}"));
            if (found.QualityStatus == "low_confidence" && found.QualityFlags is { Count: > 0 })
                MetricRows.Add(new("质量提示", string.Join(" / ", found.QualityFlags.Select(FormatQualityFlag))));

            foreach (var pk in found.Peaks)
            {
                var isReliable = string.Equals(pk.QualityStatus, "reliable", StringComparison.OrdinalIgnoreCase);
                var snrText = pk.Snr is { } s ? $"SNR={s:F1}" : "SNR=-";
                var stabText = pk.SubwindowStability is { } st ? $" · 分半稳定={st:F2}" : "";
                PeakRows.Add(new(
                    pk.Band,
                    pk.ColorHex,
                    $"{pk.CenterFreqHz:F2} Hz",
                    $"{pk.PowerLog10:F3}",
                    $"{pk.BandwidthHz:F2} Hz",
                    isReliable ? "可信" : "低置信",
                    isReliable ? "#DCFCE7" : "#FEF3C7",
                    isReliable ? "#166534" : "#92400E",
                    $"{snrText}{stabText}"));
            }
        }
        RaiseFlags();
    }

    private void RaiseFlags()
    {
        RaisePropertyChanged(nameof(HasData));
        RaisePropertyChanged(nameof(HasWarnings));
        RaisePropertyChanged(nameof(WarningsText));
    }

    private static string FormatQualityFlag(string flag) => flag switch
    {
        "low_r_squared" => "低拟合优度(R²<0.70)",
        "hit_max_peaks" => "触及最大峰数",
        "short_window" => "短窗(<5段)",
        "borderline_peak_width" => "峰宽触边",
        "knee_out_of_range" => "拐点越界",
        _ => flag,
    };

    private static string EscapeCsv(string value) =>
        value.Contains(',') || value.Contains('"')
            ? $"\"{value.Replace("\"", "\"\"")}\""
            : value;
}
