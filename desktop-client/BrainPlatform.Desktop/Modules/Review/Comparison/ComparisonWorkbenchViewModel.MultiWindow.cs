using System.Collections.ObjectModel;
using System.Globalization;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Comparison;

public sealed record MultiWindowSummaryRow(
    string Metric,
    string ConditionAStats,
    string ConditionBStats,
    string DeltaStats,
    string Status,
    string Reasons);

public sealed partial class ComparisonWorkbenchViewModel
{
    public ObservableCollection<FrozenComparisonSide> ConditionAWindows { get; } = [];
    public ObservableCollection<FrozenComparisonSide> ConditionBWindows { get; } = [];
    public ObservableCollection<MultiWindowSummaryRow> MultiWindowRows { get; } = [];

    private MultiWindowComparisonResponse? multiWindowResponse;
    public MultiWindowComparisonResponse? MultiWindowResponse => multiWindowResponse;
    public string CrossRecordingGateNotice => "跨录音生产门禁已关闭：需完成真实同人配对验收 G3 后放开";
    public bool CanRunMultiWindow => ConditionAWindows.Count > 0 && ConditionBWindows.Count > 0 && !isBusy && client is IMultiWindowComparisonClient;

    private void ResetMultiResults()
    {
        MultiWindowRows.Clear();
        multiWindowResponse = null;
        RaisePropertyChanged(nameof(MultiWindowResponse));
    }

    public void AddCurrentSideAToMultiWindow()
    {
        if (sideA is null) return;
        InvalidateComparisonOutputs("多窗条件已变化");
        ConditionAWindows.Add(sideA);
        RaisePropertyChanged(nameof(CanRunMultiWindow));
        StatusText = $"已加入条件 A 多窗列表（共 {ConditionAWindows.Count} 窗）。";
    }

    public void AddCurrentSideBToMultiWindow()
    {
        if (sideB is null) return;
        InvalidateComparisonOutputs("多窗条件已变化");
        ConditionBWindows.Add(sideB);
        RaisePropertyChanged(nameof(CanRunMultiWindow));
        StatusText = $"已加入条件 B 多窗列表（共 {ConditionBWindows.Count} 窗）。";
    }

    public void ClearMultiWindows()
    {
        InvalidateComparisonOutputs("多窗已清空");
        ConditionAWindows.Clear();
        ConditionBWindows.Clear();
        MultiWindowRows.Clear();
        multiWindowResponse = null;
        RaisePropertyChanged(nameof(MultiWindowResponse));
        RaisePropertyChanged(nameof(CanRunMultiWindow));
    }

    public async Task RunMultiWindowComputeAsync(CancellationToken cancellationToken = default)
    {
        if (client is not IMultiWindowComparisonClient multiClient || !CanRunMultiWindow) return;
        ResetMultiResults();
        using var owner = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        current = owner;
        IsBusy = true;
        StatusText = "正在计算多窗等权统计（均值 / 中位数 / 样本标准差）…";
        try
        {
            var req = new MultiWindowComparisonComputeRequest(
                RuleVersion: "comparison-multi-v1",
                PairingMode: "condition_mean",
                AllowCommonChannelSubset: allowCommonChannelSubset,
                Metrics: ["psd", "rbp", "specparam", "connectivity", "source_localization"],
                ConditionAWindows: ConditionAWindows.Select((s, i) => ToMultiItem(s, $"A_{i + 1}")).ToArray(),
                ConditionBWindows: ConditionBWindows.Select((s, i) => ToMultiItem(s, $"B_{i + 1}")).ToArray());
            var resp = await multiClient.ComputeMultiWindowComparisonAsync(req, owner.Token);
            if (current != owner) return;
            multiWindowResponse = resp;
            MultiWindowRows.Clear();
            foreach (var s in resp.Summaries)
            {
                MultiWindowRows.Add(new MultiWindowSummaryRow(
                    $"{s.Label} ({s.DeltaUnit})",
                    FormatCond(s.NValidA, s.NExcludedA, s.MeanA, s.MedianA, s.SampleStdA, s.Unit),
                    FormatCond(s.NValidB, s.NExcludedB, s.MeanB, s.MedianB, s.SampleStdB, s.Unit),
                    s.DeltaMean is double dm ? $"{dm:+0.000;-0.000;0.000} {s.DeltaUnit}" : "—",
                    s.Status,
                    s.Reasons.Count > 0 ? string.Join("；", s.Reasons) : "正常"));
            }
            RaisePropertyChanged(nameof(MultiWindowResponse));
            StatusText = $"多窗统计完成（{resp.Summaries.Count} 项指标）。";
        }
        catch (Exception ex)
        {
            if (current == owner) StatusText = $"多窗统计失败：{ex.Message}";
        }
        finally
        {
            if (current == owner) { current = null; IsBusy = false; }
        }
    }

    private static MultiWindowSideItem ToMultiItem(FrozenComparisonSide s, string windowKey) => new(
        s.RecordingId, s.ConditionLabel, windowKey, null, s.StartSeconds, s.EndSeconds,
        s.MontageId, s.SelectedReference, s.ChannelNames, s.LowHz, s.HighHz, s.NotchHz,
        s.Band, s.ConnectivityMetric, s.Preprocessing,
        s.CustomLowHz, s.CustomHighHz, s.SpecparamFreqMinHz, s.SpecparamFreqMaxHz,
        s.SpecparamMode, s.SpecparamMaxPeaks, s.SourceSha256, s.SnapshotDigest);

    private static string FormatCond(int nValid, int nExcl, double? mean, double? med, double? sd, string unit) =>
        nValid == 0
            ? $"有效 0 / 排除 {nExcl}"
            : string.Create(CultureInfo.InvariantCulture,
                $"n={nValid}(excl {nExcl}) 均值 {mean:F3} 中位 {med:F3} SD {(sd is double v ? v.ToString("F3", CultureInfo.InvariantCulture) : "—")} {unit}");
}
