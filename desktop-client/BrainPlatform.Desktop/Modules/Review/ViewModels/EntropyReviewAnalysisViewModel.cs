using System.Collections.ObjectModel;
using System.Globalization;
using System.Text;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Shared.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record EntropyOptionItem(string Id, string Label);
public sealed record EntropyDurationOption(double Seconds, string Label);

public sealed record EntropyChannelRow(
    string Channel,
    string PeMedianText,
    string PeIqrText,
    string PeWindowsText,
    string SeMedianText,
    string SeIqrText,
    string SeWindowsText,
    string QualityText,
    string QualityBgHex,
    string QualityFgHex,
    string ReasonToolTip);

public sealed class EntropyReviewAnalysisViewModel : ObservableObject
{
    private EntropyAnalyzeResponse? latestResponse;
    private string selectedMetric = "permutation_entropy";
    private double selectedWindowSeconds = 60.0d;
    private bool followCursor = false;
    private string selectedChannel = string.Empty;
    private readonly ResearchChannelSelection channelSelection = new();
    private string statusText = "打开面板后自动计算归一化排列熵与频谱熵。";
    private string metadataSummaryText = string.Empty;
    private string provenanceSummaryText = string.Empty;
    private string topomapSummaryText = string.Empty;
    private EntropyTopomapDto? activeTopomap;
    private EntropyChannelResultDto? activeChannelResult;

    public IReadOnlyList<EntropyOptionItem> MetricOptions { get; } =
    [
        new("permutation_entropy", "排列熵 (PE, order=3)"),
        new("spectral_entropy", "频谱熵 (SE, 1–40 Hz)"),
    ];

    public IReadOnlyList<EntropyDurationOption> WindowDurationOptions { get; } =
    [
        new(30.0d, "30 秒"),
        new(60.0d, "60 秒"),
        new(120.0d, "120 秒"),
        new(300.0d, "300 秒"),
    ];

    public ObservableCollection<string> AvailableChannels { get; } = [];
    public ObservableCollection<EntropyChannelRow> ChannelRows { get; } = [];
    public bool IsUpdatingChannels => channelSelection.IsRefreshing;

    public string SelectedMetric
    {
        get => selectedMetric;
        set
        {
            if (!SetProperty(ref selectedMetric, value)) return;
            UpdateTopomapView();
        }
    }

    public double SelectedWindowSeconds
    {
        get => selectedWindowSeconds;
        set => SetProperty(ref selectedWindowSeconds, value);
    }

    public bool FollowCursor
    {
        get => followCursor;
        set => SetProperty(ref followCursor, value);
    }

    public string SelectedChannel
    {
        get => selectedChannel;
        set
        {
            if (channelSelection.ShouldIgnoreTransientClear(value)) return;
            if (!SetProperty(ref selectedChannel, value)) return;
            UpdateActiveChannel();
        }
    }

    public string StatusText { get => statusText; private set => SetProperty(ref statusText, value); }
    public string MetadataSummaryText { get => metadataSummaryText; private set => SetProperty(ref metadataSummaryText, value); }
    public string ProvenanceSummaryText { get => provenanceSummaryText; private set => SetProperty(ref provenanceSummaryText, value); }
    public string TopomapSummaryText { get => topomapSummaryText; private set => SetProperty(ref topomapSummaryText, value); }
    public EntropyTopomapDto? ActiveTopomap { get => activeTopomap; private set => SetProperty(ref activeTopomap, value); }
    public EntropyChannelResultDto? ActiveChannelResult { get => activeChannelResult; private set => SetProperty(ref activeChannelResult, value); }

    private bool isStale;
    public bool HasData => latestResponse is not null;
    public bool CanExport => HasData && !isStale;
    public bool HasWarnings => latestResponse?.Warnings is { Count: > 0 };
    public string WarningsText => latestResponse?.Warnings is { Count: > 0 } w ? string.Join("；", w) : string.Empty;

    public void SetLoadingStatus(string message) => StatusText = message;
    public void MarkStale(string message) { isStale = true; StatusText = message; RaiseFlags(); }

    public void Clear(string message)
    {
        isStale = false;
        latestResponse = null;
        channelSelection.Clear(AvailableChannels);
        selectedChannel = string.Empty;
        RaisePropertyChanged(nameof(SelectedChannel));
        ChannelRows.Clear();
        ActiveTopomap = null;
        ActiveChannelResult = null;
        MetadataSummaryText = string.Empty;
        ProvenanceSummaryText = string.Empty;
        TopomapSummaryText = string.Empty;
        StatusText = message;
        RaiseFlags();
    }

    public void ApplyResponse(EntropyAnalyzeResponse response, double? requestedEnd = null)
    {
        isStale = false;
        latestResponse = response;
        selectedChannel = channelSelection.ReplaceOptions(
            AvailableChannels, response.ChannelNames, SelectedChannel) ?? string.Empty;
        RaisePropertyChanged(nameof(SelectedChannel));

        var effRef = ResearchDisplayFormatter.FormatReference(response.Provenance);
        MetadataSummaryText =
            ReviewIntervalText.Coverage(response.StartSeconds, response.EndSeconds, requestedEnd)
            + $" · {response.ChannelNames.Count} 导 · {effRef}";
        ProvenanceSummaryText =
            $"算法 {response.AlgorithmVersion} · AntroPy {response.AntropyVersion} · {response.SegmentWindowSeconds:g}s 窗 / {response.SegmentStepSeconds:g}s 步 · 完整滑窗 {response.TotalWindowCount} · 采样率 {response.SamplingRateHz:F0} Hz · 排除非皮层: {(response.ExcludedNonCorticalChannels.Count > 0 ? string.Join(", ", response.ExcludedNonCorticalChannels) : "无")}";
        ChannelRows.Clear();
        foreach (var ch in response.Channels)
        {
            var pe = ch.PermutationEntropy;
            var se = ch.SpectralEntropy;
            var (qLabel, bg, fg) = (pe.Available && se.Available)
                ? ("有效", "#DCFCE7", "#166534")
                : (pe.Available || se.Available)
                    ? ("部分有效", "#FEF3C7", "#92400E")
                    : ("不可用", "#FEE2E2", "#991B1B");
            var reason = string.Join("；", new[] { pe.UnavailableReason, se.UnavailableReason }
                .Where(r => !string.IsNullOrWhiteSpace(r))
                .Select(FormatReason!));
            ChannelRows.Add(new(
                ch.Channel,
                pe.Median is { } pm ? $"{pm:F3}" : "—",
                pe.Iqr is { } pi ? $"{pi:F3}" : "—",
                $"{pe.ValidWindowCount}/{pe.TotalWindowCount}",
                se.Median is { } sm ? $"{sm:F3}" : "—",
                se.Iqr is { } si ? $"{si:F3}" : "—",
                $"{se.ValidWindowCount}/{se.TotalWindowCount}",
                qLabel,
                bg,
                fg,
                string.IsNullOrWhiteSpace(reason) ? "PE 与 SE 均满足 ≥3 个清洁窗口" : reason));
        }
        UpdateTopomapView();
        UpdateActiveChannel();
        StatusText = ActiveChannelResult is null
            ? $"所选通道“{SelectedChannel}”不在本次熵值结果中；已保留选择，请检查导联映射。"
            : "已就绪";
        RaiseFlags();
    }

    private void UpdateTopomapView()
    {
        if (latestResponse is null)
        {
            ActiveTopomap = null;
            TopomapSummaryText = string.Empty;
            return;
        }
        var map = selectedMetric == "spectral_entropy"
            ? latestResponse.SpectralTopomap
            : latestResponse.PermutationTopomap;
        ActiveTopomap = map;
        TopomapSummaryText = map.Available
            && map.MeanValue is { } mean
            && map.MinValue is { } min
            && map.MaxValue is { } max
            && map.SpatialCoverageRatio is { } coverage
            ? $"均值 {mean:F3} · 范围 [{min:F3}, {max:F3}] · 覆盖 {coverage * 100:F0}%"
            : map.UnavailableReason ?? "皮层地形图不可用";
    }

    private void UpdateActiveChannel()
    {
        if (latestResponse is null) { ActiveChannelResult = null; return; }
        ActiveChannelResult = latestResponse.Channels.FirstOrDefault(c =>
            string.Equals(c.Channel, SelectedChannel, StringComparison.OrdinalIgnoreCase));
    }

    public string? BuildCsvContent()
    {
        if (latestResponse is null) return null;
        var res = latestResponse;
        var sb = new StringBuilder();
        sb.AppendLine($"# recording_id={res.RecordingId},algorithm={res.AlgorithmVersion},antropy={res.AntropyVersion},start_s={res.StartSeconds.ToString(CultureInfo.InvariantCulture)},end_s={res.EndSeconds.ToString(CultureInfo.InvariantCulture)},window_s={res.SegmentWindowSeconds.ToString(CultureInfo.InvariantCulture)},step_s={res.SegmentStepSeconds.ToString(CultureInfo.InvariantCulture)},input_digest={res.Provenance?.GetValueOrDefault("input_digest")}");
        if (res.Provenance is { Count: > 0 }) sb.AppendLine($"# provenance_json={EscapeCsv(System.Text.Json.JsonSerializer.Serialize(res.Provenance))}");
        sb.AppendLine("Channel,PE_Available,PE_Status,PE_Reason,PE_ValidWindows,PE_TotalWindows,PE_Median,PE_Q25,PE_Q75,PE_IQR,SE_Available,SE_Status,SE_Reason,SE_ValidWindows,SE_TotalWindows,SE_Median,SE_Q25,SE_Q75,SE_IQR");
        foreach (var ch in res.Channels)
        {
            var pe = ch.PermutationEntropy;
            var se = ch.SpectralEntropy;
            sb.AppendLine(string.Join(",",
                EscapeCsv(ch.Channel),
                pe.Available ? "true" : "false", EscapeCsv(pe.QualityStatus), EscapeCsv(pe.UnavailableReason ?? ""),
                pe.ValidWindowCount.ToString(CultureInfo.InvariantCulture), pe.TotalWindowCount.ToString(CultureInfo.InvariantCulture),
                Num(pe.Median), Num(pe.Q25), Num(pe.Q75), Num(pe.Iqr),
                se.Available ? "true" : "false", EscapeCsv(se.QualityStatus), EscapeCsv(se.UnavailableReason ?? ""),
                se.ValidWindowCount.ToString(CultureInfo.InvariantCulture), se.TotalWindowCount.ToString(CultureInfo.InvariantCulture),
                Num(se.Median), Num(se.Q25), Num(se.Q75), Num(se.Iqr)));
        }
        return sb.ToString();
    }

    private void RaiseFlags()
    {
        RaisePropertyChanged(nameof(HasData));
        RaisePropertyChanged(nameof(CanExport));
        RaisePropertyChanged(nameof(HasWarnings));
        RaisePropertyChanged(nameof(WarningsText));
    }

    private static string Num(double? v) => v is { } d ? d.ToString("F6", CultureInfo.InvariantCulture) : "";
    private static string EscapeCsv(string v) => v.IndexOfAny([',', '"', '\r', '\n']) >= 0 ? $"\"{v.Replace("\"", "\"\"")}\"" : v;
    private static string FormatReason(string code) => code switch
    {
        "FLAT_SIGNAL" => "平直信号",
        "INSUFFICIENT_CLEAN_WINDOWS" => "清洁窗口不足 3 个",
        "NYQUIST_BELOW_SPECTRAL_BAND" => "采样率低于 1–40 Hz 频谱熵要求",
        _ => code,
    };
}
