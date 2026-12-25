using System.Collections.ObjectModel;
using System.Globalization;
using System.Text;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Shared.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record EnvCapOption(string Id, string Label);
public sealed record EnvCapValueOption(double Value, string Label);
public sealed record EnvCapIntOption(int Value, string Label);
public sealed record EnvCapStateRow(
    int StateId, string StateLabel, string OccupancyText, string OccurrenceText,
    string MeanDurationText, string MeanEnvelopeText, string BinCountText);
public sealed record EnvCapTransitionRow(string FromLabel, string RowSummary);
public sealed record EnvCapDiagnosticRow(string Name, string Value);

public sealed class EnvelopeCapReviewViewModel : ObservableObject
{
    private EnvelopeCapAnalyzeResponse? latestResponse;
    private string selectedBand = "alpha";
    private double selectedIntervalSeconds = 120.0d;
    private double selectedBinMs = 100.0d;
    private string selectedStandardizeMode = "channel_zscore";
    private string selectedFrameSelectionMode = "all_valid";
    private int selectedStateCount = 4;
    private int randomSeed = 42;
    private int selectedStateId = 1;
    private double cursorSeconds;
    private bool isStale;
    private string statusText = "打开面板后自动计算探索性包络共激活模式。";
    private string metadataSummaryText = string.Empty;
    private string provenanceSummaryText = string.Empty;
    private string statePatternTitle = "CAP 状态空间包络模式";
    private EnvelopeCapStateSummaryDto? activeState;

    public IReadOnlyList<EnvCapOption> BandOptions { get; } =
    [
        new("delta", "Delta (1–4 Hz)"),
        new("theta", "Theta (4–8 Hz)"),
        new("alpha", "Alpha (8–13 Hz)"),
        new("beta", "Beta (13–30 Hz)"),
        new("gamma", "Gamma (30–50 Hz)"),
    ];
    public IReadOnlyList<EnvCapValueOption> IntervalOptions { get; } =
    [
        new(60.0d, "60 秒区间"),
        new(120.0d, "120 秒区间"),
        new(300.0d, "300 秒区间"),
        new(0.0d, "整段录音"),
    ];
    public IReadOnlyList<EnvCapValueOption> BinMsOptions { get; } =
    [
        new(50.0d, "50 ms"),
        new(100.0d, "100 ms"),
        new(250.0d, "250 ms"),
        new(500.0d, "500 ms"),
    ];
    public IReadOnlyList<EnvCapOption> StandardizeOptions { get; } =
    [
        new("channel_zscore", "通道 z-score"),
        new("raw_uv", "原始包络 (µV)"),
    ];
    public IReadOnlyList<EnvCapOption> FrameSelectionOptions { get; } =
    [
        new("all_valid", "全部有效分箱"),
        new("gfp_quantile", "高 GFP (Top 20%)"),
    ];
    public IReadOnlyList<EnvCapIntOption> StateCountOptions { get; } =
        Enumerable.Range(2, 7).Select(k => new EnvCapIntOption(k, $"K={k}")).ToArray();

    public ObservableCollection<EnvCapStateRow> StateRows { get; } = [];
    public ObservableCollection<EnvCapTransitionRow> TransitionRows { get; } = [];
    public ObservableCollection<EnvCapDiagnosticRow> DiagnosticRows { get; } = [];

    public string SelectedBand { get => selectedBand; set => SetProperty(ref selectedBand, value); }
    public double SelectedIntervalSeconds { get => selectedIntervalSeconds; set => SetProperty(ref selectedIntervalSeconds, value); }
    public double SelectedBinMs { get => selectedBinMs; set => SetProperty(ref selectedBinMs, value); }
    public string SelectedStandardizeMode { get => selectedStandardizeMode; set => SetProperty(ref selectedStandardizeMode, value); }
    public string SelectedFrameSelectionMode { get => selectedFrameSelectionMode; set => SetProperty(ref selectedFrameSelectionMode, value); }
    public int SelectedStateCount { get => selectedStateCount; set => SetProperty(ref selectedStateCount, value); }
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
    public string StatePatternTitle { get => statePatternTitle; private set => SetProperty(ref statePatternTitle, value); }
    public EnvelopeCapStateSummaryDto? ActiveState { get => activeState; private set => SetProperty(ref activeState, value); }
    public EnvelopeCapAnalyzeResponse? LatestResponse => latestResponse;
    public IReadOnlyList<string> Channels => latestResponse?.Channels ?? [];
    public IReadOnlyList<EnvelopeCapBinRowDto> Bins => latestResponse?.Bins ?? [];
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

    public void MarkCurrent()
    {
        isStale = false;
        StatusText = "探索性包络 CAP 就绪";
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
        StatePatternTitle = "CAP 状态空间包络模式";
        StatusText = message;
        RaiseAll();
    }

    public void ApplyResponse(EnvelopeCapAnalyzeResponse response)
    {
        latestResponse = response;
        isStale = false;
        var effRef = ResearchDisplayFormatter.FormatReference(response.Provenance);
        MetadataSummaryText =
            ReviewIntervalText.Coverage(response.ActualStartSeconds, response.ActualEndSeconds, response.RequestedEndSeconds)
            + $" · 覆盖率 {response.CoverageRatio * 100:F0}% · {response.Channels.Count} 导 · {effRef}";
        ProvenanceSummaryText =
            $"KMeans (K={response.StateCount}, seed={response.RandomSeed}, 标准化={response.StandardizeMode}) · 5次 ARI 均值={response.Stability.MeanAri:F3} / 最小={response.Stability.MinAri:F3} · 地形图={(response.TopomapAvailable ? "可用" : "已禁用")}";
        StatusText = "已就绪";

        StateRows.Clear();
        foreach (var s in response.States)
        {
            StateRows.Add(new(
                s.StateId, s.StateLabel,
                $"{s.Occupancy * 100:F1}%",
                $"{s.OccurrencePerValidMin:F2} /min",
                $"{s.MeanDurationSeconds:F2} s",
                $"{s.MeanEnvelopeUv:F2} µV",
                $"{s.BinCount}"));
        }

        TransitionRows.Clear();
        foreach (var t in response.TransitionMatrix)
        {
            var summary = t.Probabilities is null
                ? $"无出边 ({t.UnavailableReason})"
                : string.Join("  ", t.Probabilities.Select((p, idx) =>
                    $"→CAP{idx + 1}{(idx + 1 == t.FromStateId ? "(自)" : "")}:{p * 100:F0}%")) + $"  [n={t.OutgoingCount}]";
            TransitionRows.Add(new(t.FromStateLabel, summary));
        }

        DiagnosticRows.Clear();
        DiagnosticRows.Add(new("稳定性 ARI (5次)", $"均值 {response.Stability.MeanAri:F4} · 最小 {response.Stability.MinAri:F4}"));
        if (!response.TopomapAvailable && !string.IsNullOrEmpty(response.TopomapUnavailableReason))
            DiagnosticRows.Add(new("地形图门禁", response.TopomapUnavailableReason));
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
        if (latestResponse is null) { ActiveState = null; StatePatternTitle = "CAP 状态空间包络模式"; return; }
        var state = latestResponse.States.FirstOrDefault(s => s.StateId == selectedStateId)
                    ?? latestResponse.States.FirstOrDefault();
        ActiveState = state;
        StatePatternTitle = state is null
            ? "CAP 状态空间包络模式"
            : $"{state.StateLabel} 空间包络分布（均值 {state.MeanEnvelopeUv:F2} {latestResponse.EnvelopeUnit}）";
    }

    public string? BuildCsvContent()
    {
        if (latestResponse is null || isStale) return null;
        var res = latestResponse;
        var sb = new StringBuilder();
        var inv = CultureInfo.InvariantCulture;
        var provJson = res.Provenance is null ? "{}" : JsonSerializer.Serialize(res.Provenance);
        sb.AppendLine($"# recording_id={res.RecordingId},algorithm={res.AlgorithmVersion},implementation={res.ImplementationVersion},band={res.Band},unit={res.EnvelopeUnit},sfreq_hz={res.SfreqHz.ToString("G17", inv)},channels={string.Join("|", res.Channels)},excluded_non_cortical={string.Join("|", res.ExcludedNonCorticalChannels)},excluded_constant_channel_count={res.ExcludedConstantChannelCount},start_s={res.ActualStartSeconds.ToString("G17", inv)},end_s={res.ActualEndSeconds.ToString("G17", inv)},bin_ms={res.EnvelopeBinMs.ToString("G17", inv)},effective_bin_s={res.EffectiveBinSeconds.ToString("G17", inv)},edge_trim_s={res.EdgeTrimSeconds.ToString("G17", inv)},valid_duration_s={res.ValidDurationSeconds.ToString("G17", inv)},coverage_ratio={res.CoverageRatio.ToString("G17", inv)},state_count={res.StateCount},standardize_mode={res.StandardizeMode},frame_selection_mode={res.FrameSelectionMode},seed={res.RandomSeed},mean_ari={res.Stability.MeanAri.ToString("G17", inv)},min_ari={res.Stability.MinAri.ToString("G17", inv)}");
        sb.AppendLine($"# warnings={string.Join(" | ", res.Warnings)}");
        sb.AppendLine($"# provenance_json={provJson}");
        sb.AppendLine("[Bins]");
        sb.AppendLine("GridIndex,StartSample,EndSample,StartSec,EndSec,CenterSec,Available,UnavailableReason,StateId,StateLabel,GfpUv");
        foreach (var b in res.Bins)
        {
            sb.AppendLine(string.Join(",",
                b.GridIndex.ToString(inv), b.StartSample.ToString(inv), b.EndSample.ToString(inv),
                b.StartSeconds.ToString("G17", inv), b.EndSeconds.ToString("G17", inv), b.CenterSeconds.ToString("G17", inv),
                b.Available ? "true" : "false", EscapeCsv(b.UnavailableReason ?? ""),
                b.StateId?.ToString(inv) ?? "", EscapeCsv(b.StateLabel ?? ""),
                b.GfpUv?.ToString("G17", inv) ?? ""));
        }
        sb.AppendLine("[StateSummaries]");
        sb.AppendLine("StateId,StateLabel,BinCount,Occupancy,RunCount,OccurrencePerValidMin,MeanDurationSec,MeanEnvelopeUv,MaxEnvelopeUv");
        foreach (var s in res.States)
        {
            sb.AppendLine(string.Join(",",
                s.StateId.ToString(inv), EscapeCsv(s.StateLabel), s.BinCount.ToString(inv),
                s.Occupancy.ToString("G17", inv), s.RunCount.ToString(inv),
                s.OccurrencePerValidMin.ToString("G17", inv), s.MeanDurationSeconds.ToString("G17", inv),
                s.MeanEnvelopeUv.ToString("G17", inv), s.MaxEnvelopeUv.ToString("G17", inv)));
        }
        sb.AppendLine("[StatePatterns]");
        sb.AppendLine("StateLabel,Channel,PatternUv,PatternZ");
        foreach (var s in res.States)
        {
            for (var c = 0; c < res.Channels.Count; c++)
            {
                var pz = c < s.PatternZ.Count && s.PatternZ[c] is { } zv ? zv.ToString("G17", inv) : "";
                sb.AppendLine($"{EscapeCsv(s.StateLabel)},{EscapeCsv(res.Channels[c])},{s.PatternUv[c].ToString("G17", inv)},{pz}");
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
            sb.AppendLine($"{c.StateCount.ToString(inv)},{c.SilhouetteScore.ToString("G17", inv)},{c.SampleSize.ToString(inv)}");
        sb.AppendLine("[Stability]");
        sb.AppendLine("Seed,Ari");
        for (var i = 0; i < res.Stability.Seeds.Count && i < res.Stability.AriValues.Count; i++)
            sb.AppendLine($"{res.Stability.Seeds[i].ToString(inv)},{res.Stability.AriValues[i].ToString("G17", inv)}");
        return sb.ToString();
    }

    private void RaiseAll()
    {
        RaisePropertyChanged(nameof(Channels));
        RaisePropertyChanged(nameof(Bins));
        RaisePropertyChanged(nameof(HasData));
        RaisePropertyChanged(nameof(IsStale));
        RaisePropertyChanged(nameof(CanExport));
        RaisePropertyChanged(nameof(HasWarnings));
        RaisePropertyChanged(nameof(WarningsText));
    }

    private static string EscapeCsv(string v) => v.IndexOfAny([',', '"', '\r', '\n']) >= 0 ? $"\"{v.Replace("\"", "\"\"")}\"" : v;
}
