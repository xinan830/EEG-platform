using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Analysis;

public sealed record InspectionKeyValueRow(string Label, string Value);

public sealed record InspectionDriftRow(string FieldLabel, string LastComputedValue, string CurrentSettingValue);

public sealed record InspectionCheckRow(string Level, string Glyph, string Message);

/// <summary>Snapshot of current frontend settings used strictly for drift comparison.</summary>
public sealed record ReviewCurrentSettingsContext(
    string MontageId,
    string ReferenceLabel,
    bool PreprocessingEnabled,
    string BadChannelPolicy,
    IReadOnlyList<string> BadChannels,
    string ArtifactRejectionPolicy,
    string ArtifactRemovalMethod,
    IReadOnlyList<int> ConfirmedIcaExcluded,
    double? FilterLowHz,
    double? FilterHighHz,
    double? NotchHz,
    string CursorModeLabel,
    string LinkStatusLabel);

/// <summary>Immutable UI projection of a backend execution snapshot + drift comparison.</summary>
public sealed class ReviewSnapshotInspectionState
{
    public static ReviewSnapshotInspectionState Empty { get; } = new()
    {
        HasSnapshot = false,
        StatusLevel = "empty",
        StatusText = "待计算",
        AlgorithmTitle = "分析信息与自检",
        AlgorithmVersionText = string.Empty,
        PreprocessingBadgeText = "暂无执行记录",
        PreprocessingMode = "none",
    };

    public bool HasSnapshot { get; init; }
    public string StatusLevel { get; init; } = "empty";
    public string StatusText { get; init; } = "待计算";
    public string AlgorithmTitle { get; init; } = string.Empty;
    public string AlgorithmVersionText { get; init; } = string.Empty;
    public bool HasIsolationNotice { get; init; }
    public string IsolationNotice { get; init; } = string.Empty;
    public bool HasDrift { get; init; }
    public string DriftNoticeText { get; init; } = string.Empty;
    public IReadOnlyList<InspectionDriftRow> DriftRows { get; init; } = [];
    public IReadOnlyList<InspectionKeyValueRow> DataInputRows { get; init; } = [];
    public IReadOnlyList<InspectionKeyValueRow> TimeWindowRows { get; init; } = [];
    public bool PreprocessingEnabled { get; init; }
    public string PreprocessingMode { get; init; } = "raw_or_filter_only";
    public string PreprocessingBadgeText { get; init; } = string.Empty;
    public IReadOnlyList<string> AppliedSteps { get; init; } = [];
    public IReadOnlyList<InspectionKeyValueRow> SignalProcessingRows { get; init; } = [];
    public IReadOnlyList<InspectionKeyValueRow> AlgorithmParamRows { get; init; } = [];
    public IReadOnlyList<InspectionCheckRow> QualityChecks { get; init; } = [];
    public double ValidCoveragePercent { get; init; }
    public bool HasValidCoverage { get; init; }
    public string ValidCoverageText { get; init; } = "—";
    public string ReproducibilitySummary { get; init; } = string.Empty;
    public string RawJson { get; init; } = string.Empty;
}

/// <summary>Builds drawer display state from backend truth and detects setting drift.</summary>
public static class ReviewExecutionSnapshotDiff
{
    public static ReviewSnapshotInspectionState BuildState(
        AnalysisExecutionSnapshotDto? snapshot,
        ReviewCurrentSettingsContext current)
    {
        if (snapshot is null)
            return ReviewSnapshotInspectionState.Empty;

        var driftRows = DetectDrift(snapshot, current);
        var hasDrift = driftRows.Count > 0;
        var baseLevel = NormalizeLevel(snapshot.OverallStatus);
        var statusLevel = baseLevel == "error" ? "error" : (hasDrift ? "changed" : baseLevel);
        var statusText = statusLevel switch
        {
            "error" => "异常",
            "changed" => "设置已变",
            "warning" => "有提示",
            _ => "正常",
        };

        var di = snapshot.DataInput;
        var tw = snapshot.TimeWindow;
        var sp = snapshot.SignalProcessing;
        var dep = snapshot.DependencyScope;

        var dataRows = new List<InspectionKeyValueRow>
        {
            new("原始通道", di.OriginalChannelCount is int oc ? $"{oc} 导" : "—"),
            new("有效电极", $"{di.EffectiveChannelCount} 导"),
            new("排除通道", di.ExcludedChannels.Count == 0 ? "无" : string.Join("、", di.ExcludedChannels)),
            new("参考方式", di.EffectiveReference == di.SelectedReference || string.IsNullOrWhiteSpace(di.SelectedReference)
                ? (string.IsNullOrWhiteSpace(di.EffectiveReference) ? di.SelectedReference : di.EffectiveReference)
                : $"{di.SelectedReference} → {di.EffectiveReference}"),
            new("原始采样率", di.OriginalSfreqHz is double osf ? $"{osf:0.##} Hz" : "—"),
            new("计算采样率", di.EffectiveSfreqHz is double esf ? $"{esf:0.##} Hz" : "—"),
            new("输入单位", string.IsNullOrWhiteSpace(di.InputUnit) ? "—" : di.InputUnit),
        };

        var timeRows = new List<InspectionKeyValueRow>
        {
            new("请求区间", FormatRange(tw.RequestedStartSeconds, tw.RequestedEndSeconds)),
            new("实际计算区间", FormatRange(tw.EffectiveStartSeconds, tw.EffectiveEndSeconds)),
            new("区间时长", tw.DurationSeconds is double dur ? $"{dur:0.##} s" : "—"),
            new("有效数据", tw.EffectiveCleanDurationSeconds is double clean ? $"{clean:0.##} s" : "—"),
            new("坏段排除", tw.RejectedArtifactDurationSeconds is double rej && rej > 0 ? $"{rej:0.##} s" : "0 s"),
            new("游标模式", current.CursorModeLabel),
            new("联动状态", current.LinkStatusLabel),
        };

        var (prepBadge, prepMode) = sp.PipelineMode switch
        {
            "fixed_model_preprocessing" => ("独立固定管线（与前端隔离）", "fixed_model_preprocessing"),
            "scientific_preprocessing" => ("预处理：已开启", "scientific_preprocessing"),
            _ => ("预处理：未开启（仅滤波/原始）", "raw_or_filter_only"),
        };

        var sigRows = new List<InspectionKeyValueRow>
        {
            new("高通 / 低通", sp.FilterLowHz is double lo && sp.FilterHighHz is double hi ? $"{lo:0.##}–{hi:0.##} Hz" : "未应用"),
            new("陷波", sp.NotchHz is double n ? $"{n:0.##} Hz" : "未开启"),
            new("坏导处理", FormatBadChannel(sp.BadChannelPolicy, sp.BadChannels)),
            new("坏段处理", FormatArtifactRejection(sp.ArtifactRejectionPolicy, sp.ArtifactRejectedDurationSeconds)),
            new("去伪迹", FormatArtifactRemoval(sp.ArtifactRemovalMethod, sp.ArtifactRemovalApplied, sp.IcaExcludedComponents, sp.ArtifactRemovalReason)),
        };

        var paramRows = snapshot.AlgorithmParams
            .Select(p => new InspectionKeyValueRow(p.Label, p.Value))
            .ToList();

        var checkRows = snapshot.QualityChecks
            .Select(c =>
            {
                var lvl = NormalizeLevel(c.Level);
                var glyph = lvl == "error" ? "●" : (lvl == "warning" ? "▲" : "●");
                return new InspectionCheckRow(lvl, glyph, c.Message);
            })
            .ToList();

        var hasCov = tw.ValidCoverageRatio is double;
        var covPct = tw.ValidCoverageRatio is double r ? Math.Clamp(r * 100.0, 0.0, 100.0) : 0.0;
        var digest = snapshot.Reproducibility.InputDigest;
        var shortDigest = !string.IsNullOrWhiteSpace(digest) && digest.Length > 12 ? $"{digest[..12]}…" : (digest ?? "—");

        return new ReviewSnapshotInspectionState
        {
            HasSnapshot = true,
            StatusLevel = statusLevel,
            StatusText = statusText,
            AlgorithmTitle = snapshot.AlgorithmLabel,
            AlgorithmVersionText = snapshot.AlgorithmVersion,
            HasIsolationNotice = !string.IsNullOrWhiteSpace(dep.IsolationNotice),
            IsolationNotice = dep.IsolationNotice ?? string.Empty,
            HasDrift = hasDrift,
            DriftNoticeText = hasDrift ? "当前设置已发生变化，显示的仍是上一次计算结果，请重新计算。" : string.Empty,
            DriftRows = driftRows,
            DataInputRows = dataRows,
            TimeWindowRows = timeRows,
            PreprocessingEnabled = sp.PreprocessingEnabled,
            PreprocessingMode = prepMode,
            PreprocessingBadgeText = prepBadge,
            AppliedSteps = sp.AppliedSteps,
            SignalProcessingRows = sigRows,
            AlgorithmParamRows = paramRows,
            QualityChecks = checkRows,
            HasValidCoverage = hasCov,
            ValidCoveragePercent = covPct,
            ValidCoverageText = hasCov ? $"{covPct:0.0}%" : "—",
            ReproducibilitySummary = $"{snapshot.Reproducibility.RecordingKey} · 摘要 {shortDigest}",
            RawJson = ExecutionSnapshotParser.SerializePrettyJson(snapshot),
        };
    }

    private static List<InspectionDriftRow> DetectDrift(AnalysisExecutionSnapshotDto snap, ReviewCurrentSettingsContext cur)
    {
        var drifts = new List<InspectionDriftRow>();
        var dep = snap.DependencyScope;
        var sp = snap.SignalProcessing;
        var di = snap.DataInput;

        if (dep.DependsOnMontage && !string.IsNullOrWhiteSpace(di.SelectedMontageId) &&
            !string.IsNullOrWhiteSpace(cur.MontageId) &&
            !string.Equals(di.SelectedMontageId, cur.MontageId, StringComparison.OrdinalIgnoreCase))
        {
            drifts.Add(new("参考导联", di.SelectedReference, cur.ReferenceLabel));
        }

        if (dep.DependsOnBadChannels)
        {
            var lastBad = NormalizePolicy(sp.BadChannelPolicy);
            var curBad = NormalizePolicy(cur.BadChannelPolicy);
            if (!string.Equals(lastBad, curBad, StringComparison.OrdinalIgnoreCase) ||
                (lastBad != "none" && !SameStringSet(sp.BadChannels, cur.BadChannels)))
            {
                drifts.Add(new("坏导策略", FormatBadChannel(lastBad, sp.BadChannels), FormatBadChannel(curBad, cur.BadChannels)));
            }
        }

        if (dep.DependsOnArtifactRejection)
        {
            var lastArt = NormalizePolicy(sp.ArtifactRejectionPolicy);
            var curArt = NormalizePolicy(cur.ArtifactRejectionPolicy);
            if (!string.Equals(lastArt, curArt, StringComparison.OrdinalIgnoreCase))
            {
                drifts.Add(new("坏段策略", FormatArtifactRejection(lastArt, sp.ArtifactRejectedDurationSeconds), FormatArtifactRejection(curArt, null)));
            }
        }

        if (dep.DependsOnArtifactRemoval)
        {
            var lastRem = NormalizePolicy(sp.ArtifactRemovalMethod);
            var curRem = NormalizePolicy(cur.ArtifactRemovalMethod);
            if (!string.Equals(lastRem, curRem, StringComparison.OrdinalIgnoreCase) ||
                (lastRem == "ica_infomax" && !SameIntSet(sp.IcaExcludedComponents, cur.ConfirmedIcaExcluded)))
            {
                drifts.Add(new("去伪迹",
                    FormatArtifactRemoval(lastRem, sp.ArtifactRemovalApplied, sp.IcaExcludedComponents, null),
                    FormatArtifactRemoval(curRem, curRem != "none", cur.ConfirmedIcaExcluded, null)));
            }
        }

        return drifts;
    }

    private static string NormalizeLevel(string? level) => level?.Trim().ToLowerInvariant() switch
    {
        "error" => "error",
        "warning" or "warn" => "warning",
        "changed" => "changed",
        _ => "ok",
    };

    private static string NormalizePolicy(string? policy) =>
        string.IsNullOrWhiteSpace(policy) ? "none" : policy.Trim().ToLowerInvariant();

    private static bool SameStringSet(IReadOnlyList<string> a, IReadOnlyList<string> b) =>
        a.Select(x => x.Trim().ToLowerInvariant()).OrderBy(x => x)
         .SequenceEqual(b.Select(x => x.Trim().ToLowerInvariant()).OrderBy(x => x));

    private static bool SameIntSet(IReadOnlyList<int> a, IReadOnlyList<int> b) =>
        a.Distinct().OrderBy(x => x).SequenceEqual(b.Distinct().OrderBy(x => x));

    private static string FormatRange(double? s, double? e) =>
        s is double sv && e is double ev ? $"{sv:0.##}–{ev:0.##} s" : "—";

    private static string FormatFilter(double lo, double hi, double? notch) =>
        notch is double n ? $"{lo:0.##}–{hi:0.##} Hz / 陷波 {n:0.##} Hz" : $"{lo:0.##}–{hi:0.##} Hz";

    private static string FormatBadChannel(string policy, IReadOnlyList<string> channels) => policy switch
    {
        "interpolate" => channels.Count > 0 ? $"插值 ({string.Join("、", channels)})" : "插值",
        "exclude" => channels.Count > 0 ? $"排除 ({string.Join("、", channels)})" : "排除",
        _ => "未启用",
    };

    private static string FormatArtifactRejection(string policy, double? rejectedS) => policy switch
    {
        "reject" => rejectedS is double r && r > 0 ? $"排除 ({r:0.##} s)" : "排除",
        "annotate" => "仅标注",
        _ => "未启用",
    };

    private static string FormatArtifactRemoval(string method, bool applied, IReadOnlyList<int> ics, string? reason)
    {
        if (method == "none") return "未启用";
        if (!applied) return string.IsNullOrWhiteSpace(reason) ? $"{method}（未应用）" : $"{method}（{reason}）";
        return method switch
        {
            "ica_infomax" => ics.Count > 0
                ? $"ICA 已应用（剔除 {string.Join(", ", ics.Select(i => $"IC{i:00}"))}）"
                : "ICA 已应用（未剔除成分）",
            "ssp_eog" => "SSP 去眼电",
            "eog_regression" => "EOG 回归",
            _ => method,
        };
    }
}
