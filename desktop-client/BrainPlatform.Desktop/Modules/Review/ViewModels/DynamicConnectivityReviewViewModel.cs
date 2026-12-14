using System.Collections.ObjectModel;
using System.Globalization;
using System.Text;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Shared.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record DynConnOption(string Id, string Label);
public sealed record DynConnValueOption(double Value, string Label);
public sealed record DynConnIntOption(int Value, string Label);
public sealed record DynConnStateRow(
    int StateId, string StateLabel, string OccupancyText, string OccurrenceText,
    string MeanDurationText, string MeanStrengthText, string WindowCountText);
public sealed record DynConnTransitionRow(string FromLabel, string RowSummary);
public sealed record DynConnDiagnosticRow(string Name, string Value);

public sealed class DynamicConnectivityReviewViewModel : ObservableObject
{
    private DynamicConnectivityStatesResponse? latestResponse;
    private string selectedMetric = "wpli";
    private string selectedBand = "alpha";
    private double selectedIntervalSeconds = 120.0d;
    private double selectedWindowSeconds = 10.0d;
    private double selectedStepSeconds = 5.0d;
    private int selectedStateCount = 4;
    private bool standardizeEdges;
    private int randomSeed = 42;
    private int selectedStateId = 1;
    private double cursorSeconds;
    private bool isStale;
    private string statusText = "打开面板后自动计算动态功能连接状态。";
    private string metadataSummaryText = string.Empty;
    private string provenanceSummaryText = string.Empty;
    private string stateMatrixTitle = "状态平均连接矩阵";
    private DynamicConnectivityStateSummaryDto? activeState;

    public IReadOnlyList<DynConnOption> MetricOptions { get; } =
    [
        new("wpli", "去偏平方 wPLI"),
        new("coherence", "平方相干 (Coherence)"),
        new("plv", "锁相值 (PLV)"),
    ];
    public IReadOnlyList<DynConnOption> BandOptions { get; } =
    [
        new("delta", "Delta (1–4 Hz)"),
        new("theta", "Theta (4–8 Hz)"),
        new("alpha", "Alpha (8–13 Hz)"),
        new("beta", "Beta (13–30 Hz)"),
        new("gamma", "Gamma (30–50 Hz)"),
    ];
    public IReadOnlyList<DynConnValueOption> IntervalOptions { get; } =
    [
        new(60.0d, "60 秒区间"),
        new(120.0d, "120 秒区间"),
        new(300.0d, "300 秒区间"),
        new(0.0d, "整段录音"),
    ];
    public IReadOnlyList<DynConnValueOption> WindowOptions { get; } =
    [
        new(10.0d, "窗 10s"),
        new(15.0d, "窗 15s"),
        new(20.0d, "窗 20s"),
        new(25.0d, "窗 25s"),
        new(30.0d, "窗 30s"),
    ];
    public IReadOnlyList<DynConnValueOption> StepOptions { get; } =
    [
        new(2.0d, "步 2s"),
        new(5.0d, "步 5s"),
        new(10.0d, "步 10s"),
    ];
    public IReadOnlyList<DynConnIntOption> StateCountOptions { get; } =
        Enumerable.Range(2, 7).Select(k => new DynConnIntOption(k, $"K={k}")).ToArray();

    public ObservableCollection<DynConnStateRow> StateRows { get; } = [];
    public ObservableCollection<DynConnTransitionRow> TransitionRows { get; } = [];
    public ObservableCollection<DynConnDiagnosticRow> DiagnosticRows { get; } = [];

    public static double MinimumWindowSecondsForBand(string band) =>
        string.Equals(band, "delta", StringComparison.OrdinalIgnoreCase) ? 25.0d : 10.0d;

    public string SelectedMetric { get => selectedMetric; set => SetProperty(ref selectedMetric, value); }
    public string SelectedBand
    {
        get => selectedBand;
        set
        {
            if (SetProperty(ref selectedBand, value))
            {
                var minWin = MinimumWindowSecondsForBand(value);
                if (selectedWindowSeconds < minWin)
                    SelectedWindowSeconds = minWin;
            }
        }
    }
    public double SelectedIntervalSeconds { get => selectedIntervalSeconds; set => SetProperty(ref selectedIntervalSeconds, value); }
    public double SelectedWindowSeconds
    {
        get => selectedWindowSeconds;
        set
        {
            var clamped = Math.Max(value, MinimumWindowSecondsForBand(selectedBand));
            if (SetProperty(ref selectedWindowSeconds, clamped) && selectedStepSeconds > clamped)
                SelectedStepSeconds = clamped;
        }
    }
    public double SelectedStepSeconds { get => selectedStepSeconds; set => SetProperty(ref selectedStepSeconds, value); }
    public int SelectedStateCount { get => selectedStateCount; set => SetProperty(ref selectedStateCount, value); }
    public bool StandardizeEdges { get => standardizeEdges; set => SetProperty(ref standardizeEdges, value); }
    public int RandomSeed { get => randomSeed; set => SetProperty(ref randomSeed, value); }

    public int SelectedStateId
    {
        get => selectedStateId;
        set { if (SetProperty(ref selectedStateId, value)) UpdateActiveState(); }
    }

    public double CursorSeconds { get => cursorSeconds; set => SetProperty(ref cursorSeconds, value); }
    public string StatusText { get => statusText; private set => SetProperty(ref statusText, value); }
    public string MetadataSummaryText { get => metadataSummaryText; private set => SetProperty(ref metadataSummaryText, value); }
    public string ProvenanceSummaryText { get => provenanceSummaryText; private set => SetProperty(ref provenanceSummaryText, value); }
    public string StateMatrixTitle { get => stateMatrixTitle; private set => SetProperty(ref stateMatrixTitle, value); }
    public DynamicConnectivityStateSummaryDto? ActiveState { get => activeState; private set => SetProperty(ref activeState, value); }
    public DynamicConnectivityStatesResponse? LatestResponse => latestResponse;
    public IReadOnlyList<string> Channels => latestResponse?.Channels ?? [];
    public IReadOnlyList<DynamicConnectivityWindowRowDto> Windows => latestResponse?.Windows ?? [];
    public bool HasData => latestResponse is not null;
    public bool IsStale => isStale;
    public bool CanExport => HasData && !isStale;
    public bool HasWarnings => latestResponse?.Warnings is { Count: > 0 };
    public string WarningsText => latestResponse?.Warnings is { Count: > 0 } w ? string.Join("；", w) : string.Empty;

    public void SetLoadingStatus(string message) => StatusText = message;

    public void MarkStale(string message)
    {
        isStale = true;
        StatusText = message;
        RaisePropertyChanged(nameof(IsStale));
        RaisePropertyChanged(nameof(CanExport));
    }

    internal void MarkCurrent(string message)
    {
        isStale = false;
        StatusText = message;
        RaisePropertyChanged(nameof(IsStale));
        RaisePropertyChanged(nameof(CanExport));
    }

    public void Clear(string message)
    {
        latestResponse = null;
        isStale = false;
        StateRows.Clear();
        TransitionRows.Clear();
        DiagnosticRows.Clear();
        ActiveState = null;
        MetadataSummaryText = string.Empty;
        ProvenanceSummaryText = string.Empty;
        StateMatrixTitle = "状态平均连接矩阵";
        StatusText = message;
        RaiseAll();
    }

    public void ApplyResponse(DynamicConnectivityStatesResponse response)
    {
        latestResponse = response;
        isStale = false;
        var effRef = response.Provenance?.GetValueOrDefault("effective_reference")?.ToString() ?? "未指定";
        MetadataSummaryText =
            $"{response.MetricLabel} · {response.BandLabel} | {response.ActualStartSeconds:F1}–{response.ActualEndSeconds:F1}s | 覆盖 {response.ValidWindowCount}/{response.TotalWindowCount} 窗 ({response.CoverageRatio * 100:F1}% · 有效 {response.ValidDurationSeconds:F1}s) | 参考: {effRef}";
        ProvenanceSummaryText =
            $"KMeans (K={response.StateCount}, seed={response.RandomSeed}, 边标准化={(response.StandardizeEdges ? "开" : "关")}) · 5次重复 ARI 均值={response.Stability.MeanAri:F3} / 最小={response.Stability.MinAri:F3} · 单位: {response.EdgeWeightUnit}";
        StatusText = $"状态聚类完成（{response.Channels.Count} 皮层通道）";

        StateRows.Clear();
        foreach (var s in response.States)
        {
            StateRows.Add(new(
                s.StateId, s.StateLabel,
                $"{s.Occupancy * 100:F1}%",
                $"{s.OccurrencePerValidMin:F2} /min",
                $"{s.MeanDurationSeconds:F1} s",
                $"{s.MeanStrength:F3}",
                $"{s.WindowCount}"));
        }

        TransitionRows.Clear();
        foreach (var t in response.TransitionMatrix)
        {
            var summary = t.Probabilities is null
                ? $"无出边 ({t.UnavailableReason})"
                : string.Join("  ", t.Probabilities.Select((p, idx) =>
                    $"→S{idx + 1}{(idx + 1 == t.FromStateId ? "(自)" : "")}:{p * 100:F0}%")) + $"  [n={t.OutgoingCount}]";
            TransitionRows.Add(new(t.FromStateLabel, summary));
        }

        DiagnosticRows.Clear();
        DiagnosticRows.Add(new("稳定性 ARI (5次)", $"均值 {response.Stability.MeanAri:F4} · 最小 {response.Stability.MinAri:F4}"));
        if (response.SilhouetteCandidates.Count > 0)
        {
            var silSummary = string.Join(" | ", response.SilhouetteCandidates.Select(c => $"K={c.StateCount}:{c.SilhouetteScore:F3}"));
            DiagnosticRows.Add(new("候选 K 轮廓系数", silSummary));
        }

        if (response.States.Count > 0 && !response.States.Any(s => s.StateId == selectedStateId))
            selectedStateId = response.States[0].StateId;
        UpdateActiveState();
        RaisePropertyChanged(nameof(SelectedStateId));
        RaiseAll();
    }

    private void UpdateActiveState()
    {
        if (latestResponse is null) { ActiveState = null; StateMatrixTitle = "状态平均连接矩阵"; return; }
        var state = latestResponse.States.FirstOrDefault(s => s.StateId == selectedStateId)
                    ?? latestResponse.States.FirstOrDefault();
        ActiveState = state;
        StateMatrixTitle = state is null
            ? "状态平均连接矩阵"
            : $"{state.StateLabel} 平均连接矩阵（原始 {latestResponse.EdgeWeightUnit} · 均值 {state.MeanStrength:F3}）";
    }

    public string? BuildCsvContent()
    {
        if (latestResponse is null || isStale) return null;
        var res = latestResponse;
        var sb = new StringBuilder();
        var inv = CultureInfo.InvariantCulture;
        var provJson = res.Provenance is null ? "{}" : JsonSerializer.Serialize(res.Provenance);
        sb.AppendLine($"# recording_id={res.RecordingId},algorithm={res.AlgorithmVersion},implementation={res.ImplementationVersion},metric={res.Metric},band={res.Band},unit={res.EdgeWeightUnit},sfreq_hz={res.SfreqHz.ToString("G17", inv)},channels={string.Join("|", res.Channels)},excluded_non_cortical={string.Join("|", res.ExcludedNonCorticalChannels)},excluded_constant_edge_count={res.ExcludedConstantEdgeCount},start_s={res.ActualStartSeconds.ToString("G17", inv)},end_s={res.ActualEndSeconds.ToString("G17", inv)},window_s={res.EffectiveWindowSeconds.ToString("G17", inv)},step_s={res.EffectiveStepSeconds.ToString("G17", inv)},valid_duration_s={res.ValidDurationSeconds.ToString("G17", inv)},coverage_ratio={res.CoverageRatio.ToString("G17", inv)},state_count={res.StateCount},standardize_edges={res.StandardizeEdges},seed={res.RandomSeed},mean_ari={res.Stability.MeanAri.ToString("G17", inv)},min_ari={res.Stability.MinAri.ToString("G17", inv)}");
        sb.AppendLine($"# warnings={string.Join(" | ", res.Warnings)}");
        sb.AppendLine($"# provenance_json={provJson}");
        sb.AppendLine("[Windows]");
        sb.AppendLine("GridIndex,StartSample,EndSample,StartSec,EndSec,CenterSec,Available,UnavailableReason,StateId,StateLabel,MeanStrength,CleanEpochs,TotalEpochs");
        foreach (var w in res.Windows)
        {
            sb.AppendLine(string.Join(",",
                w.GridIndex.ToString(inv), w.StartSample.ToString(inv), w.EndSample.ToString(inv),
                w.StartSeconds.ToString("G17", inv), w.EndSeconds.ToString("G17", inv), w.CenterSeconds.ToString("G17", inv),
                w.Available ? "true" : "false", EscapeCsv(w.UnavailableReason ?? ""),
                w.StateId?.ToString(inv) ?? "", EscapeCsv(w.StateLabel ?? ""),
                w.MeanStrength?.ToString("G17", inv) ?? "",
                w.CleanEpochCount?.ToString(inv) ?? "", w.EpochCount?.ToString(inv) ?? ""));
        }
        sb.AppendLine("[StateSummaries]");
        sb.AppendLine("StateId,StateLabel,WindowCount,Occupancy,RunCount,OccurrencePerValidMin,MeanDurationSec,MeanStrength,MaxStrength");
        foreach (var s in res.States)
        {
            sb.AppendLine(string.Join(",",
                s.StateId.ToString(inv), EscapeCsv(s.StateLabel), s.WindowCount.ToString(inv),
                s.Occupancy.ToString("G17", inv), s.RunCount.ToString(inv),
                s.OccurrencePerValidMin.ToString("G17", inv), s.MeanDurationSeconds.ToString("G17", inv),
                s.MeanStrength.ToString("G17", inv), s.MaxStrength.ToString("G17", inv)));
        }
        sb.AppendLine("[StateMatrices]");
        sb.AppendLine($"StateLabel,RowChannel,{string.Join(",", res.Channels.Select(EscapeCsv))}");
        foreach (var s in res.States)
        {
            for (var r = 0; r < res.Channels.Count; r++)
            {
                var vals = s.MeanMatrix[r].Select(v => v.ToString("G17", inv));
                sb.AppendLine($"{EscapeCsv(s.StateLabel)},{EscapeCsv(res.Channels[r])},{string.Join(",", vals)}");
            }
        }
        sb.AppendLine("[Transitions]");
        sb.AppendLine($"FromState,OutgoingCount,UnavailableReason,{string.Join(",", res.States.Select(s => EscapeCsv(s.StateLabel)))}");
        foreach (var t in res.TransitionMatrix)
        {
            var probs = t.Probabilities is null
                ? Enumerable.Repeat("", res.States.Count)
                : t.Probabilities.Select(p => p.ToString("G17", inv));
            sb.AppendLine($"{EscapeCsv(t.FromStateLabel)},{t.OutgoingCount.ToString(inv)},{EscapeCsv(t.UnavailableReason ?? "")},{string.Join(",", probs)}");
        }
        sb.AppendLine("[SilhouetteCandidates]");
        sb.AppendLine("StateCount,SilhouetteScore,SampleSize");
        foreach (var c in res.SilhouetteCandidates)
        {
            sb.AppendLine($"{c.StateCount.ToString(inv)},{c.SilhouetteScore.ToString("G17", inv)},{c.SampleSize.ToString(inv)}");
        }
        sb.AppendLine("[Stability]");
        sb.AppendLine("Seed,Ari");
        for (var i = 0; i < res.Stability.Seeds.Count && i < res.Stability.AriValues.Count; i++)
        {
            sb.AppendLine($"{res.Stability.Seeds[i].ToString(inv)},{res.Stability.AriValues[i].ToString("G17", inv)}");
        }
        return sb.ToString();
    }

    private void RaiseAll()
    {
        RaisePropertyChanged(nameof(Channels));
        RaisePropertyChanged(nameof(Windows));
        RaisePropertyChanged(nameof(HasData));
        RaisePropertyChanged(nameof(IsStale));
        RaisePropertyChanged(nameof(CanExport));
        RaisePropertyChanged(nameof(HasWarnings));
        RaisePropertyChanged(nameof(WarningsText));
    }

    private static string EscapeCsv(string v) => v.IndexOfAny([',', '"', '\r', '\n']) >= 0 ? $"\"{v.Replace("\"", "\"\"")}\"" : v;
}
