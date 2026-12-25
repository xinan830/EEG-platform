using System.Collections.ObjectModel;
using System.Globalization;
using System.Text;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Shared.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record HmmOption(string Id, string Label);
public sealed record HmmValueOption(double Value, string Label);
public sealed record HmmIntOption(int Value, string Label);
public sealed record HmmStateRow(
    int StateId, string StateLabel, string OccupancyText, string OccurrenceText,
    string MeanDurationText, string MeanEnvelopeText, string BinCountText);
public sealed record HmmTransitionRow(string FromLabel, string RowSummary);
public sealed record HmmDiagnosticRow(string Name, string Value);

public sealed class GaussianHmmReviewViewModel : ObservableObject
{
    private GaussianHmmAnalyzeResponse? latestResponse;
    private string selectedBand = "alpha";
    private double selectedIntervalSeconds = 120.0d;
    private double selectedBinMs = 100.0d;
    private string selectedStandardizeMode = "channel_zscore";
    private string selectedCovarianceType = "diag";
    private int selectedStateCount = 4;
    private int randomSeed = 42;
    private int selectedStateId = 1;
    private double cursorSeconds;
    private bool isStale;
    private string statusText = "打开面板后自动拟合观测空间 Gaussian-HMM。";
    private string metadataSummaryText = string.Empty;
    private string convergenceSummaryText = string.Empty;
    private string statePatternTitle = "HMM 状态发射包络均值";
    private GaussianHmmStateSummaryDto? activeState;

    public IReadOnlyList<HmmOption> BandOptions { get; } =
    [
        new("delta", "Delta (1–4 Hz)"),
        new("theta", "Theta (4–8 Hz)"),
        new("alpha", "Alpha (8–13 Hz)"),
        new("beta", "Beta (13–30 Hz)"),
        new("gamma", "Gamma (30–50 Hz)"),
    ];
    public IReadOnlyList<HmmValueOption> IntervalOptions { get; } =
    [
        new(60.0d, "60 秒区间"),
        new(120.0d, "120 秒区间"),
        new(300.0d, "300 秒区间"),
        new(0.0d, "整段录音"),
    ];
    public IReadOnlyList<HmmValueOption> BinMsOptions { get; } =
    [
        new(50.0d, "50 ms"),
        new(100.0d, "100 ms"),
        new(250.0d, "250 ms"),
        new(500.0d, "500 ms"),
    ];
    public IReadOnlyList<HmmOption> StandardizeOptions { get; } =
    [
        new("channel_zscore", "通道 z-score"),
        new("raw_uv", "原始包络 (µV)"),
    ];
    public IReadOnlyList<HmmOption> CovarianceOptions { get; } =
    [
        new("diag", "对角协方差 (diag)"),
        new("spherical", "球形协方差 (spherical)"),
        new("full", "全协方差 (full)"),
    ];
    public IReadOnlyList<HmmIntOption> StateCountOptions { get; } =
        Enumerable.Range(2, 7).Select(k => new HmmIntOption(k, $"K={k}")).ToArray();

    public ObservableCollection<HmmStateRow> StateRows { get; } = [];
    public ObservableCollection<HmmTransitionRow> LearnedTransitionRows { get; } = [];
    public ObservableCollection<HmmTransitionRow> EmpiricalTransitionRows { get; } = [];
    public ObservableCollection<HmmDiagnosticRow> DiagnosticRows { get; } = [];

    public string SelectedBand { get => selectedBand; set => SetProperty(ref selectedBand, value); }
    public double SelectedIntervalSeconds { get => selectedIntervalSeconds; set => SetProperty(ref selectedIntervalSeconds, value); }
    public double SelectedBinMs { get => selectedBinMs; set => SetProperty(ref selectedBinMs, value); }
    public string SelectedStandardizeMode { get => selectedStandardizeMode; set => SetProperty(ref selectedStandardizeMode, value); }
    public string SelectedCovarianceType { get => selectedCovarianceType; set => SetProperty(ref selectedCovarianceType, value); }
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
    public string ConvergenceSummaryText { get => convergenceSummaryText; private set => SetProperty(ref convergenceSummaryText, value); }
    public string StatePatternTitle { get => statePatternTitle; private set => SetProperty(ref statePatternTitle, value); }
    public GaussianHmmStateSummaryDto? ActiveState { get => activeState; private set => SetProperty(ref activeState, value); }
    public GaussianHmmAnalyzeResponse? LatestResponse => latestResponse;
    public IReadOnlyList<string> Channels => latestResponse?.Channels ?? [];
    public IReadOnlyList<GaussianHmmBinRowDto> Bins => latestResponse?.Bins ?? [];
    public bool HasData => latestResponse is not null;
    public bool IsStale => isStale;
    public bool CanExport => HasData && !isStale;
    public bool HasWarnings => latestResponse?.Warnings is { Count: > 0 };
    public string WarningsText => latestResponse?.Warnings is { Count: > 0 } w ? string.Join("；", w) : string.Empty;

    public void SetLoadingStatus(string message) => StatusText = message;

    public void MarkCurrent()
    {
        isStale = false;
        RaisePropertyChanged(nameof(IsStale));
        RaisePropertyChanged(nameof(CanExport));
    }

    public void MarkStale(string message)
    {
        isStale = true;
        StatusText = message;
        RaisePropertyChanged(nameof(IsStale));
        RaisePropertyChanged(nameof(CanExport));
    }

    public void Clear(string message)
    {
        latestResponse = null;
        isStale = false;
        StateRows.Clear();
        LearnedTransitionRows.Clear();
        EmpiricalTransitionRows.Clear();
        DiagnosticRows.Clear();
        ActiveState = null;
        MetadataSummaryText = string.Empty;
        ConvergenceSummaryText = string.Empty;
        StatePatternTitle = "HMM 状态发射包络均值";
        StatusText = message;
        RaiseAll();
    }

    public void ApplyResponse(GaussianHmmAnalyzeResponse response)
    {
        latestResponse = response;
        isStale = false;
        var effRef = ResearchDisplayFormatter.FormatReference(response.Provenance);
        MetadataSummaryText =
            ReviewIntervalText.Coverage(response.ActualStartSeconds, response.ActualEndSeconds, response.RequestedEndSeconds)
            + $" · 覆盖率 {response.CoverageRatio * 100:F0}% · {response.Channels.Count} 导 · {effRef}";
        ConvergenceSummaryText =
            $"已收敛 ({response.Convergence.ConvergedRestartCount}/{response.Convergence.RestartCount} 次重启, iter={response.Convergence.NIterUsed}, cov={response.CovarianceType}) · LL={response.Convergence.LogLikelihood:F1} · AIC={response.Convergence.Aic:F1} · BIC={response.Convergence.Bic:F1} · ARI均值={response.Stability.MeanAri?.ToString("F3") ?? "不可评估"}";
        StatusText = "已收敛";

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

        LearnedTransitionRows.Clear();
        foreach (var t in response.LearnedTransitionMatrix)
        {
            var summary = t.Probabilities is null
                ? $"不可用 ({t.UnavailableReason})"
                : string.Join("  ", t.Probabilities.Select((p, idx) =>
                    $"→S{idx + 1}{(idx + 1 == t.FromStateId ? "(自)" : "")}:{p * 100:F0}%"));
            LearnedTransitionRows.Add(new(t.FromStateLabel, summary));
        }

        EmpiricalTransitionRows.Clear();
        foreach (var t in response.EmpiricalTransitionMatrix)
        {
            var summary = t.Probabilities is null
                ? $"无出边 ({t.UnavailableReason})"
                : string.Join("  ", t.Probabilities.Select((p, idx) =>
                    $"→S{idx + 1}{(idx + 1 == t.FromStateId ? "(自)" : "")}:{p * 100:F0}%")) + $"  [n={t.OutgoingCount}]";
            EmpiricalTransitionRows.Add(new(t.FromStateLabel, summary));
        }

        DiagnosticRows.Clear();
        DiagnosticRows.Add(new("收敛与稳定性", $"收敛 {response.Stability.ConvergedCount}/{response.Stability.RepeatCount} 次 · ARI 均值 {response.Stability.MeanAri?.ToString("F4") ?? "不可评估"} · 最小 {response.Stability.MinAri?.ToString("F4") ?? "不可评估"}"));
        if (!response.TopomapAvailable && !string.IsNullOrEmpty(response.TopomapUnavailableReason))
            DiagnosticRows.Add(new("地形图门禁", response.TopomapUnavailableReason));
        if (response.CandidateKDiagnostics.Count > 0)
        {
            var candSummary = string.Join(" | ", response.CandidateKDiagnostics.Select(c => $"K={c.StateCount}:BIC={c.Bic:F0}"));
            DiagnosticRows.Add(new("候选 K BIC", candSummary));
        }

        if (response.States.Count > 0 && !response.States.Any(s => s.StateId == selectedStateId))
            selectedStateId = response.States[0].StateId;
        UpdateActiveState();
        RaisePropertyChanged(nameof(SelectedStateId));
        RaiseAll();
    }

    private void UpdateActiveState()
    {
        if (latestResponse is null) { ActiveState = null; StatePatternTitle = "HMM 状态发射包络均值"; return; }
        var state = latestResponse.States.FirstOrDefault(s => s.StateId == selectedStateId)
                    ?? latestResponse.States.FirstOrDefault();
        ActiveState = state;
        StatePatternTitle = state is null
            ? "HMM 状态发射包络均值"
            : $"{state.StateLabel} 发射均值分布（均值 {state.MeanEnvelopeUv:F2} {latestResponse.EnvelopeUnit}）";
    }

    public string? BuildCsvContent()
    {
        if (latestResponse is null || isStale) return null;
        var res = latestResponse;
        var sb = new StringBuilder();
        var inv = CultureInfo.InvariantCulture;
        var provJson = res.Provenance is null ? "{}" : JsonSerializer.Serialize(res.Provenance);
        sb.AppendLine($"# recording_id={res.RecordingId},algorithm={res.AlgorithmVersion},model_family={res.ModelFamily},hmmlearn={res.HmmlearnVersion},implementation={res.ImplementationVersion},band={res.Band},unit={res.EnvelopeUnit},sfreq_hz={res.SfreqHz.ToString("G17", inv)},channels={string.Join("|", res.Channels)},excluded_non_cortical={string.Join("|", res.ExcludedNonCorticalChannels)},excluded_constant_channel_count={res.ExcludedConstantChannelCount},start_s={res.ActualStartSeconds.ToString("G17", inv)},end_s={res.ActualEndSeconds.ToString("G17", inv)},bin_ms={res.EnvelopeBinMs.ToString("G17", inv)},effective_bin_s={res.EffectiveBinSeconds.ToString("G17", inv)},edge_trim_s={res.EdgeTrimSeconds.ToString("G17", inv)},valid_run_count={res.ValidRunCount},valid_duration_s={res.ValidDurationSeconds.ToString("G17", inv)},coverage_ratio={res.CoverageRatio.ToString("G17", inv)},state_count={res.StateCount},covariance_type={res.CovarianceType},standardize_mode={res.StandardizeMode},converged={res.Convergence.Converged},n_iter_used={res.Convergence.NIterUsed},log_likelihood={res.Convergence.LogLikelihood.ToString("G17", inv)},aic={res.Convergence.Aic.ToString("G17", inv)},bic={res.Convergence.Bic.ToString("G17", inv)},best_seed={res.Convergence.BestSeed},mean_ari={res.Stability.MeanAri?.ToString("G17", inv)},min_ari={res.Stability.MinAri?.ToString("G17", inv)}");
        sb.AppendLine($"# warnings={string.Join(" | ", res.Warnings)}");
        sb.AppendLine($"# provenance_json={provJson}");
        sb.AppendLine("[Bins]");
        sb.AppendLine("GridIndex,StartSample,EndSample,StartSec,EndSec,CenterSec,Available,UnavailableReason,StateId,StateLabel,PosteriorProb");
        foreach (var b in res.Bins)
        {
            sb.AppendLine(string.Join(",",
                b.GridIndex.ToString(inv), b.StartSample.ToString(inv), b.EndSample.ToString(inv),
                b.StartSeconds.ToString("G17", inv), b.EndSeconds.ToString("G17", inv), b.CenterSeconds.ToString("G17", inv),
                b.Available ? "true" : "false", EscapeCsv(b.UnavailableReason ?? ""),
                b.StateId?.ToString(inv) ?? "", EscapeCsv(b.StateLabel ?? ""),
                b.PosteriorProb?.ToString("G17", inv) ?? ""));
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
        sb.AppendLine("[StateEmissions]");
        sb.AppendLine("StateLabel,Channel,EmissionMeanUv,EmissionMeanZ,EmissionVarUv2");
        foreach (var s in res.States)
        {
            for (var c = 0; c < res.Channels.Count; c++)
            {
                var pz = c < s.EmissionMeanZ.Count && s.EmissionMeanZ[c] is { } zv ? zv.ToString("G17", inv) : "";
                sb.AppendLine($"{EscapeCsv(s.StateLabel)},{EscapeCsv(res.Channels[c])},{s.EmissionMeanUv[c]?.ToString("G17", inv) ?? ""},{pz},{s.EmissionVarUv2[c]?.ToString("G17", inv) ?? ""}");
            }
        }
        sb.AppendLine("[LearnedTransitions]");
        sb.AppendLine($"FromState,{string.Join(",", res.States.Select(s => EscapeCsv(s.StateLabel)))}");
        foreach (var t in res.LearnedTransitionMatrix)
        {
            var probs = t.Probabilities is null
                ? Enumerable.Repeat("", res.States.Count)
                : t.Probabilities.Select(p => p.ToString("G17", inv));
            sb.AppendLine($"{EscapeCsv(t.FromStateLabel)},{string.Join(",", probs)}");
        }
        sb.AppendLine("[EmpiricalTransitions]");
        sb.AppendLine($"FromState,OutgoingCount,UnavailableReason,{string.Join(",", res.States.Select(s => EscapeCsv(s.StateLabel)))}");
        foreach (var t in res.EmpiricalTransitionMatrix)
        {
            var probs = t.Probabilities is null
                ? Enumerable.Repeat("", res.States.Count)
                : t.Probabilities.Select(p => p.ToString("G17", inv));
            sb.AppendLine($"{EscapeCsv(t.FromStateLabel)},{t.OutgoingCount?.ToString(inv) ?? ""},{EscapeCsv(t.UnavailableReason ?? "")},{string.Join(",", probs)}");
        }
        sb.AppendLine("[CandidateKDiagnostics]");
        sb.AppendLine("StateCount,NParams,LogLikelihood,Aic,Bic");
        foreach (var c in res.CandidateKDiagnostics)
            sb.AppendLine($"{c.StateCount.ToString(inv)},{c.NParams.ToString(inv)},{c.LogLikelihood.ToString("G17", inv)},{c.Aic.ToString("G17", inv)},{c.Bic.ToString("G17", inv)}");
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
