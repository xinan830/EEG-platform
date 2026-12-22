using System.Collections.ObjectModel;
using System.Globalization;
using System.Text;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Shared.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record PacSurrogateOption(int Count, string Label);
public sealed record PacDurationOption(double Seconds, string Label);
public sealed record PacMetricRow(string Name, string Value);

public sealed class PacReviewAnalysisViewModel : ObservableObject
{
    private PacAnalyzeResponse? latestResponse;
    private string? channelMontageId;
    private bool hasChannelMontage;
    private readonly ResearchChannelSelection channelSelection = new();
    public bool IsUpdatingChannels => channelSelection.IsRefreshing;
    private double selectedWindowSeconds = 60.0d;
    private int selectedSurrogateCount = 200;
    private bool showSignificanceOverlay = true;
    private bool followCursor = false;
    private string selectedChannel = string.Empty;
    private int selectedPhaseIndex = -1;
    private int selectedAmpIndex = -1;
    private string statusText = "打开面板后自动计算 Tort MI 相位—幅值耦合。";
    private string metadataSummaryText = string.Empty;
    private string provenanceSummaryText = string.Empty;
    private PacChannelResultDto? activeChannelResult;

    public IReadOnlyList<PacDurationOption> WindowDurationOptions { get; } =
    [
        new(30.0d, "30 秒"),
        new(60.0d, "60 秒"),
        new(120.0d, "120 秒"),
    ];

    public IReadOnlyList<PacSurrogateOption> SurrogateOptions { get; } =
    [
        new(200, "200 次置换 (推荐)"),
        new(100, "100 次置换 (快速)"),
        new(0, "仅效应量 MI (无显著性)"),
    ];

    public ObservableCollection<string> AvailableChannels { get; } = [];
    public ObservableCollection<PacMetricRow> DetailRows { get; } = [];

    public double SelectedWindowSeconds
    {
        get => selectedWindowSeconds;
        set => SetProperty(ref selectedWindowSeconds, value);
    }

    public int SelectedSurrogateCount
    {
        get => selectedSurrogateCount;
        set => SetProperty(ref selectedSurrogateCount, value);
    }

    public bool ShowSignificanceOverlay
    {
        get => showSignificanceOverlay;
        set => SetProperty(ref showSignificanceOverlay, value);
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

    public int SelectedPhaseIndex
    {
        get => selectedPhaseIndex;
        set { if (SetProperty(ref selectedPhaseIndex, value)) UpdateCellDetails(); }
    }

    public int SelectedAmpIndex
    {
        get => selectedAmpIndex;
        set { if (SetProperty(ref selectedAmpIndex, value)) UpdateCellDetails(); }
    }

    public string StatusText { get => statusText; private set => SetProperty(ref statusText, value); }
    public string MetadataSummaryText { get => metadataSummaryText; private set => SetProperty(ref metadataSummaryText, value); }
    public string ProvenanceSummaryText { get => provenanceSummaryText; private set => SetProperty(ref provenanceSummaryText, value); }
    public PacChannelResultDto? ActiveChannelResult { get => activeChannelResult; private set => SetProperty(ref activeChannelResult, value); }
    public IReadOnlyList<double> PhaseFreqsHz => latestResponse?.PhaseFreqsHz ?? [];
    public IReadOnlyList<double> AmpFreqsHz => latestResponse?.AmpFreqsHz ?? [];
    private bool isStale;
    public bool HasData => latestResponse is not null;
    public bool CanExport => HasData && !isStale;
    public bool HasWarnings => latestResponse?.Warnings is { Count: > 0 };
    public string WarningsText => latestResponse?.Warnings is { Count: > 0 } w ? string.Join("；", w) : string.Empty;

    public void MarkStale(string message) { isStale = true; StatusText = message; RaiseAll(); }
    public void SetLoadingStatus(string message)
    {
        isStale = false;
        latestResponse = null;
        ActiveChannelResult = null;
        DetailRows.Clear();
        MetadataSummaryText = string.Empty;
        ProvenanceSummaryText = string.Empty;
        StatusText = message;
        RaiseAll();
    }

    public void PrepareForMontage(string? montageId)
    {
        if (hasChannelMontage && channelMontageId == montageId) return;
        hasChannelMontage = true;
        channelMontageId = montageId;
        // Keep the user's choice and option list while the new montage is prepared.
        latestResponse = null;
        ActiveChannelResult = null;
        DetailRows.Clear();
        RaiseAll();
    }

    public void SetCalculationError(string message)
    {
        latestResponse = null;
        ActiveChannelResult = null;
        DetailRows.Clear();
        MetadataSummaryText = string.Empty;
        ProvenanceSummaryText = string.Empty;
        StatusText = message;
        RaiseAll();
    }

    public void Clear(string message)
    {
        isStale = false;
        latestResponse = null;
        channelSelection.Clear(AvailableChannels);
        selectedChannel = string.Empty;
        RaisePropertyChanged(nameof(SelectedChannel));
        DetailRows.Clear();
        ActiveChannelResult = null;
        selectedPhaseIndex = -1;
        selectedAmpIndex = -1;
        MetadataSummaryText = string.Empty;
        ProvenanceSummaryText = string.Empty;
        StatusText = message;
        RaiseAll();
    }

    public void ApplyResponse(PacAnalyzeResponse response)
    {
        isStale = false;
        latestResponse = response;
        var chList = response.AvailableCorticalChannels.Count > 0 ? response.AvailableCorticalChannels : response.ChannelNames;
        selectedChannel = channelSelection.ReplaceOptions(
            AvailableChannels, chList, SelectedChannel) ?? string.Empty;

        var effRef = ResearchDisplayFormatter.FormatReference(response.Provenance);
        MetadataSummaryText =
            $"{response.StartSeconds:F1}–{response.EndSeconds:F1}s · {response.ChannelNames.Count} 通道 · {effRef}";
        ProvenanceSummaryText = response.SurrogateCount > 0
            ? $"Tort MI ({response.AlgorithmVersion}) · {response.BinCount} 相位箱 · Surrogate={response.SurrogateCount} (seed={response.RandomSeed}) · BH-FDR 族={response.FamilySize} (α={response.FdrAlpha:F2})"
            : $"Tort MI ({response.AlgorithmVersion}) · {response.BinCount} 相位箱 · 仅效应量模式（未做显著性置换）";
        UpdateActiveChannel();
        StatusText = ActiveChannelResult is null
            ? $"所选通道“{SelectedChannel}”未包含在本次 PAC 结果中；已保留选择，请检查导联映射后重算。"
            : "已就绪";
        RaisePropertyChanged(nameof(SelectedChannel));
        RaiseAll();
    }

    public void SelectCell(int phaseIdx, int ampIdx)
    {
        selectedPhaseIndex = phaseIdx;
        selectedAmpIndex = ampIdx;
        RaisePropertyChanged(nameof(SelectedPhaseIndex));
        RaisePropertyChanged(nameof(SelectedAmpIndex));
        UpdateCellDetails();
    }

    private void UpdateActiveChannel()
    {
        if (latestResponse is null) { ActiveChannelResult = null; DetailRows.Clear(); return; }
        var ch = latestResponse.Channels.FirstOrDefault(c =>
            string.Equals(c.Channel, SelectedChannel, StringComparison.OrdinalIgnoreCase));
        ActiveChannelResult = ch;
        selectedPhaseIndex = ch?.PeakPhaseFreqHz is { } pf ? IndexOfFreq(latestResponse.PhaseFreqsHz, pf) : -1;
        selectedAmpIndex = ch?.PeakAmpFreqHz is { } af ? IndexOfFreq(latestResponse.AmpFreqsHz, af) : -1;
        RaisePropertyChanged(nameof(SelectedPhaseIndex));
        RaisePropertyChanged(nameof(SelectedAmpIndex));
        UpdateCellDetails();
    }

    private void UpdateCellDetails()
    {
        DetailRows.Clear();
        if (latestResponse is null || ActiveChannelResult is not { } ch) return;
        DetailRows.Add(new("通道 / 有效 / 已检验", $"{ch.Channel} ({ch.ValidCellCount}/{ch.TotalCellCount}, 检验 {ch.TestedCellCount})"));
        DetailRows.Add(new("峰值耦合对", ch.PeakPhaseFreqHz is { } pf && ch.PeakAmpFreqHz is { } af
            ? $"{pf:F1} Hz × {af:F1} Hz (MI={ch.PeakMi:F5})"
            : "无有效耦合对"));
        if (selectedPhaseIndex >= 0 && selectedPhaseIndex < latestResponse.PhaseFreqsHz.Count &&
            selectedAmpIndex >= 0 && selectedAmpIndex < latestResponse.AmpFreqsHz.Count)
        {
            var fp = latestResponse.PhaseFreqsHz[selectedPhaseIndex];
            var fa = latestResponse.AmpFreqsHz[selectedAmpIndex];
            var mi = ch.MiMatrix[selectedPhaseIndex][selectedAmpIndex];
            var p = ch.PValueMatrix[selectedPhaseIndex][selectedAmpIndex];
            var q = ch.QValueMatrix[selectedPhaseIndex][selectedAmpIndex];
            var sig = ch.SignificantMatrix[selectedPhaseIndex][selectedAmpIndex];
            var reason = ch.UnavailableReasonMatrix[selectedPhaseIndex][selectedAmpIndex];
            var inference = ch.InferenceStatusMatrix[selectedPhaseIndex][selectedAmpIndex];

            DetailRows.Add(new("当前格频率", $"{fp:F1} Hz 相位 → {fa:F1} Hz 振幅"));
            DetailRows.Add(new("原始 Tort MI (效应量)", mi is { } mv ? $"{mv:F6}" : $"不可用 ({FormatReason(reason)})"));
            DetailRows.Add(new("经验 p 值 (Surrogate)", p is { } pv ? $"{pv:F5}" : FormatInference(inference)));
            DetailRows.Add(new("BH-FDR q 值", q is { } qv ? $"{qv:F5} ({(sig ? "q < α 显著" : "未达显著")})" : "—"));
        }
    }

    public string? BuildCsvContent()
    {
        if (latestResponse is null) return null;
        var res = latestResponse;
        var sb = new StringBuilder();
        sb.AppendLine($"# recording_id={res.RecordingId},algorithm={res.AlgorithmVersion},start_s={res.StartSeconds.ToString(CultureInfo.InvariantCulture)},end_s={res.EndSeconds.ToString(CultureInfo.InvariantCulture)},n_surrogates={res.SurrogateCount},seed={res.RandomSeed},family_size={res.FamilySize},fdr_alpha={res.FdrAlpha.ToString(CultureInfo.InvariantCulture)}");
        sb.AppendLine("# response_metadata_json=" + JsonSerializer.Serialize(res with { Channels = [] }));
        sb.AppendLine("Channel,PhaseFreqHz,AmpFreqHz,MI,PValue,QValue,SignificantFDR,UnavailableReason,InferenceStatus");
        foreach (var ch in res.Channels)
        {
            for (var ip = 0; ip < res.PhaseFreqsHz.Count; ip++)
            {
                for (var ia = 0; ia < res.AmpFreqsHz.Count; ia++)
                {
                    var mi = ch.MiMatrix[ip][ia];
                    var p = ch.PValueMatrix[ip][ia];
                    var q = ch.QValueMatrix[ip][ia];
                    var sig = ch.SignificantMatrix[ip][ia];
                    var r = ch.UnavailableReasonMatrix[ip][ia];
                    sb.AppendLine(string.Join(",",
                        EscapeCsv(ch.Channel),
                        res.PhaseFreqsHz[ip].ToString("F2", CultureInfo.InvariantCulture),
                        res.AmpFreqsHz[ia].ToString("F2", CultureInfo.InvariantCulture),
                        mi is { } mv ? mv.ToString("R", CultureInfo.InvariantCulture) : "",
                        p is { } pv ? pv.ToString("R", CultureInfo.InvariantCulture) : "",
                        q is { } qv ? qv.ToString("R", CultureInfo.InvariantCulture) : "",
                        sig ? "true" : "false",
                        EscapeCsv(r ?? ""),
                        EscapeCsv(ch.InferenceStatusMatrix[ip][ia])));
                }
            }
        }
        return sb.ToString();
    }

    private void RaiseAll()
    {
        RaisePropertyChanged(nameof(PhaseFreqsHz));
        RaisePropertyChanged(nameof(AmpFreqsHz));
        RaisePropertyChanged(nameof(HasData));
        RaisePropertyChanged(nameof(CanExport));
        RaisePropertyChanged(nameof(HasWarnings));
        RaisePropertyChanged(nameof(WarningsText));
    }

    private static int IndexOfFreq(IReadOnlyList<double> list, double target)
    {
        for (var i = 0; i < list.Count; i++)
            if (Math.Abs(list[i] - target) < 1e-6) return i;
        return -1;
    }

    private static string EscapeCsv(string v) => v.IndexOfAny([',', '"', '\r', '\n']) >= 0 ? $"\"{v.Replace("\"", "\"\"")}\"" : v;
    private static string FormatInference(string code) => code switch
    {
        "disabled" => "未运行置换检验",
        "insufficient_segment_length" => "片段过短，无法执行有效移位置换",
        "sparse_phase_bins" => "相位箱样本不足",
        "mi_unavailable" => "效应量不可用",
        _ => code,
    };
    private static string FormatReason(string? code) => code switch
    {
        "PHASE_AMP_BAND_OVERLAP" => "相位与振幅频带重叠",
        "PREPROCESSING_BAND_UNSUPPORTED" => "完整频带超出当前预处理带通",
        "PREPROCESSING_NOTCH_INTERSECTION" => "频带与预处理陷波相交",
        "NYQUIST_EXCEEDED" => "超出 Nyquist 频率",
        "INSUFFICIENT_CLEAN_SEGMENTS" or "INSUFFICIENT_SEGMENT_CYCLES" or "INSUFFICIENT_TOTAL_CYCLES" => "清洁周期数不足",
        _ => code ?? "不可用",
    };
}
