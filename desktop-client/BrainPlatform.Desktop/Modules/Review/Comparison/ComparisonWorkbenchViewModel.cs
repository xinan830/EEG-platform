using System.Collections.ObjectModel;
using System.Globalization;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Comparison;

public sealed record ComparisonRowDisplayItem(
    string Metric,
    string BandOrParam,
    string RegionOrChannel,
    string ValueA,
    string ValueB,
    string Delta,
    string Unit,
    string Status,
    string Reason);

public sealed partial class ComparisonWorkbenchViewModel : ObservableObject
{
    private readonly IComparisonClient? client;
    private FrozenComparisonSide? sideA;
    private FrozenComparisonSide? sideB;
    private ComparisonPreviewResponse? previewResponse;
    private ComparisonComputeResponse? computeResponse;
    private string statusText = "请先在回溯界面固定 A 侧与 B 侧分析窗（默认脱离播放游标）。";
    private string comparabilityBanner = string.Empty;
    private string selectedMetricTab = "psd";
    private bool allowCommonChannelSubset;
    private bool confirmMissingSubjectSamePerson;
    private bool isBusy;

    public ComparisonWorkbenchViewModel(IComparisonClient? client = null)
    {
        this.client = client;
    }

    public ObservableCollection<ComparisonRowDisplayItem> MetricRows { get; } = [];
    public ObservableCollection<string> MetricSummaryLines { get; } = [];
    public IReadOnlyList<string> AvailableMetrics { get; } = ["psd", "rbp", "specparam", "connectivity", "source_localization"];

    public FrozenComparisonSide? SideA { get => sideA; private set { if (SetProperty(ref sideA, value)) RaiseSideChanged(); } }
    public FrozenComparisonSide? SideB { get => sideB; private set { if (SetProperty(ref sideB, value)) RaiseSideChanged(); } }
    public ComparisonPreviewResponse? PreviewResponse => previewResponse;
    public ComparisonComputeResponse? ComputeResponse => computeResponse;
    public string StatusText { get => statusText; private set => SetProperty(ref statusText, value); }
    public string ComparabilityBanner { get => comparabilityBanner; private set => SetProperty(ref comparabilityBanner, value); }
    public bool IsBusy { get => isBusy; private set { if (SetProperty(ref isBusy, value)) RaiseStateFlags(); } }

    public string SelectedMetricTab
    {
        get => selectedMetricTab;
        set { if (SetProperty(ref selectedMetricTab, value)) RebuildDisplayedRows(); }
    }

    public bool AllowCommonChannelSubset
    {
        get => allowCommonChannelSubset;
        set { if (SetProperty(ref allowCommonChannelSubset, value)) InvalidateComparisonOutputs("已变更通道对齐选项，请重新预检。"); }
    }

    public bool ConfirmMissingSubjectSamePerson
    {
        get => confirmMissingSubjectSamePerson;
        set { if (SetProperty(ref confirmMissingSubjectSamePerson, value)) InvalidateComparisonOutputs("已更新同被试确认，请重新预检。"); }
    }

    public bool HasBothSides => sideA is not null && sideB is not null;
    public bool CanCompute => HasBothSides && sideA!.RecordingId == sideB!.RecordingId && !isBusy && client is not null;
    public bool CanExport => computeResponse?.Metrics.Any(m => m.Status != "blocked") == true && !isBusy;
    public string SideADisplay => FormatSide(sideA, computeResponse?.SideASummary ?? previewResponse?.SideASummary)
        ?? "未固定 A 侧（如：基线 / 睁眼 / 干预前）";
    public string SideBDisplay => FormatSide(sideB, computeResponse?.SideBSummary ?? previewResponse?.SideBSummary)
        ?? "未固定 B 侧（如：闭眼 / 干预后）";

    private static string? FormatSide(FrozenComparisonSide? side, ComparisonSideSummaryDto? summary)
    {
        if (side is null) return null;
        if (summary is null) return $"{side.SummaryLine}（待预检）";
        return $"{side.ConditionLabel} · {side.WindowLabel} · {summary.EffectiveReference} · 有效 {summary.ChannelCount} 导";
    }
    public string SideARecordingLabel => sideA?.RecordingLabel ?? "--";
    public string SideBRecordingLabel => sideB?.RecordingLabel ?? "--";

    public void FreezeSideA(FrozenComparisonSide side)
    {
        SideA = side ?? throw new ArgumentNullException(nameof(side));
        InvalidateComparisonOutputs("已固定 A 侧快照，旧差值与旧导出已失效。");
    }

    public void FreezeSideB(FrozenComparisonSide side)
    {
        SideB = side ?? throw new ArgumentNullException(nameof(side));
        InvalidateComparisonOutputs("已固定 B 侧快照，旧差值与旧导出已失效。");
    }

    public void ClearSideA()
    {
        SideA = null;
        InvalidateComparisonOutputs("已清空 A 侧，差值视图与旧导出已撤销。");
    }

    public void ClearSideB()
    {
        SideB = null;
        InvalidateComparisonOutputs("已清空 B 侧，差值视图与旧导出已撤销。");
    }

    public void SwapSides()
    {
        if (!HasBothSides) return;
        (sideA, sideB) = (sideB, sideA);
        RaiseSideChanged();
        InvalidateComparisonOutputs("已交换 A / B 方向，请重新计算 B − A。");
    }

    private CancellationTokenSource? current;
    public Task RunPreviewAsync(CancellationToken token = default) => ExecuteAsync(false, token);
    public Task RunComputeAsync(CancellationToken token = default) => ExecuteAsync(true, token);

    private async Task ExecuteAsync(bool compute, CancellationToken token)
    {
        if (!CanCompute || sideA is null || sideB is null || client is null) return;
        var a = sideA.ToRequest();
        var b = sideB.ToRequest();
        var subset = allowCommonChannelSubset;
        var confirmed = confirmMissingSubjectSamePerson;
        var preview = compute ? previewResponse : null;
        InvalidateComparisonOutputs("正在检查可比性…");
        using var owner = CancellationTokenSource.CreateLinkedTokenSource(token);
        current = owner;
        IsBusy = true;
        try
        {
            preview ??= await client.PreviewComparisonAsync(new ComparisonPreviewRequest(
                a, b, AvailableMetrics, "eeg-comparison-v1", subset, confirmed), owner.Token);
            owner.Token.ThrowIfCancellationRequested();
            if (current != owner) return;
            previewResponse = preview;
            if (compute && preview.Metrics.Any(m => m.Status != "blocked"))
            {
                StatusText = "正在计算 B − A…";
                var result = await client.ComputeComparisonAsync(new ComparisonComputeRequest(
                    a, b, AvailableMetrics, "eeg-comparison-v1", subset, confirmed, preview.PreviewDigest), owner.Token);
                owner.Token.ThrowIfCancellationRequested();
                if (current != owner) return;
                computeResponse = result;
            }
            var metrics = computeResponse?.Metrics ?? preview.Metrics;
            ComparabilityBanner = BuildBanner(preview.SubjectVerification, preview.OverlapNotice, metrics);
            RebuildSummaryLines(metrics);
            RebuildDisplayedRows();
            StatusText = metrics.All(m => m.Status == "blocked") ? "全部指标被阻断，请检查两侧参数。"
                : compute ? "计算完成，请核对各指标状态。" : "预检完成。";
        }
        catch (Exception ex)
        {
            if (current == owner) InvalidateComparisonOutputs(ex is OperationCanceledException ? "已取消。" : ex.Message);
        }
        finally
        {
            if (current == owner)
            {
                current = null;
                IsBusy = false;
                RaiseStateFlags();
            }
        }
    }

    private void InvalidateComparisonOutputs(string reason)
    {
        ResetMultiResults();
        var prior = current;
        current = null;
        prior?.Cancel();
        IsBusy = false;
        previewResponse = null;
        computeResponse = null;
        ComparabilityBanner = string.Empty;
        MetricRows.Clear();
        MetricSummaryLines.Clear();
        StatusText = HasBothSides && sideA!.RecordingId != sideB!.RecordingId
            ? "跨录音尚未验收，请固定同一录音的两个时间窗。" : reason;
        RaiseStateFlags();
    }

    private void RebuildSummaryLines(IReadOnlyList<ComparisonMetricResultDto> metrics)
    {
        MetricSummaryLines.Clear();
        foreach (var m in metrics)
        {
            var reasonText = m.Reasons.Count > 0 ? $" — {string.Join("；", m.Reasons)}" : string.Empty;
            var name = m.Metric switch
            {
                "psd" => "PSD", "rbp" => "RBP", "specparam" => "谱分解",
                "connectivity" => "功能连接", "source_localization" => "3D 源定位", _ => m.Metric
            };
            MetricSummaryLines.Add($"{name} · {StatusLabel(m.Status)}{reasonText}");
        }
    }

    private void RebuildDisplayedRows()
    {
        MetricRows.Clear();
        if (computeResponse is null) return;
        foreach (var m in computeResponse.Metrics)
        {
            if (!string.IsNullOrEmpty(selectedMetricTab) && !string.Equals(m.Metric, selectedMetricTab, StringComparison.OrdinalIgnoreCase))
                continue;
            foreach (var row in m.Rows)
            {
                MetricRows.Add(new ComparisonRowDisplayItem(
                    m.Metric,
                    ReadStr(row, "band"),
                    ReadStr(row, "channel"),
                    ReadNum(row, "a"),
                    ReadNum(row, "b"),
                    ReadSignedNum(row, "delta"),
                    ReadStr(row, "unit", m.Unit),
                    StatusLabel(ReadStr(row, "status", m.Status)),
                    ReadStr(row, "reason")));
            }
        }
    }

    private static string StatusLabel(string status) => status switch
    {
        "comparable" => "可比较", "blocked" => "不可比较", "warning" => "需复核",
        _ => status
    };

    private static string BuildBanner(string subjectVerification, string? overlapNotice, IReadOnlyList<ComparisonMetricResultDto> metrics)
    {
        var parts = new List<string> { subjectVerification switch
        {
            "same_recording" => "同一份录音",
            "verified_same_subject" => "已核对为同一被试",
            "explicitly_confirmed_same_subject" => "已手动确认为同一被试",
            _ => subjectVerification
        } };
        if (!string.IsNullOrWhiteSpace(overlapNotice)) parts.Add(overlapNotice);
        var blocked = metrics.Count(m => m.Status == "blocked");
        var warned = metrics.Count(m => m.Status == "warning");
        parts.Add($"可比指标：{metrics.Count - blocked}/{metrics.Count}" + (warned > 0 ? $"（{warned} 项警示）" : ""));
        return string.Join(" · ", parts);
    }

    private static string ReadStr(JsonElement el, string prop, string fallback = "") =>
        el.TryGetProperty(prop, out var v) && v.ValueKind == JsonValueKind.String ? (v.GetString() ?? fallback) : fallback;

    private static string ReadNum(JsonElement el, string prop) =>
        el.TryGetProperty(prop, out var v) && v.ValueKind == JsonValueKind.Number
            ? v.GetDouble().ToString("0.###", CultureInfo.InvariantCulture)
            : "—";

    private static string ReadSignedNum(JsonElement el, string prop) =>
        el.TryGetProperty(prop, out var v) && v.ValueKind == JsonValueKind.Number
            ? v.GetDouble().ToString("+0.###;-0.###;0.###", CultureInfo.InvariantCulture)
            : "—";

    private void RaiseSideChanged()
    {
        RaisePropertyChanged(nameof(SideA));
        RaisePropertyChanged(nameof(SideB));
        RaisePropertyChanged(nameof(SideARecordingLabel));
        RaisePropertyChanged(nameof(SideBRecordingLabel));
        RaisePropertyChanged(nameof(HasBothSides));
        RaiseStateFlags();
    }

    private void RaiseStateFlags()
    {
        RaisePropertyChanged(nameof(CanRunMultiWindow));
        RaisePropertyChanged(nameof(SideADisplay));
        RaisePropertyChanged(nameof(SideBDisplay));
        RaisePropertyChanged(nameof(CanCompute));
        RaisePropertyChanged(nameof(CanExport));
        RaisePropertyChanged(nameof(PreviewResponse));
        RaisePropertyChanged(nameof(ComputeResponse));
    }
}
