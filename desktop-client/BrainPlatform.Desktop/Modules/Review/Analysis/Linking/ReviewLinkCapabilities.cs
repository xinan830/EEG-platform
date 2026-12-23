using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

public static class ReviewLinkCapabilities
{
    private static readonly (string Id, double LowHz, double HighHz, string Label)[] StandardFiveBands =
    [
        ("delta", 1.0d, 4.0d, "Delta (1–4 Hz)"),
        ("theta", 4.0d, 8.0d, "Theta (4–8 Hz)"),
        ("alpha", 8.0d, 13.0d, "Alpha (8–13 Hz)"),
        ("beta", 13.0d, 30.0d, "Beta (13–30 Hz)"),
        ("gamma", 30.0d, 50.0d, "Gamma (30–50 Hz)"),
    ];

    public static IReadOnlyList<string> AllTargetPanelIds { get; } =
    [
        "psd", "rbp", "stft", "specparam", "source_localization",
        "connectivity", "dynamic_connectivity", "envelope_cap", "gaussian_hmm",
        "entropy", "microstates", "pac",
    ];

    public static bool IsLinkablePanel(string? panelId) =>
        !string.IsNullOrWhiteSpace(panelId) &&
        AllTargetPanelIds.Contains(panelId, StringComparer.OrdinalIgnoreCase);

    public static ReviewLinkTargetPreview EvaluateTarget(
        string targetPanelId,
        ReviewAnalysisLinkSnapshot snapshot,
        ReviewLinkTargetRuntimeInfo runtime,
        LinkFieldScope requestedScope = LinkFieldScope.All)
    {
        ArgumentNullException.ThrowIfNull(snapshot);
        ArgumentNullException.ThrowIfNull(runtime);

        if (runtime.IsScientificInputBlocked)
            return Blocked(targetPanelId, runtime.DisplayName, runtime.ScientificBlockReason ?? "科学输入未就绪，禁止联动。");

        var outcomes = new List<LinkFieldOutcome>();
        ReviewLinkedWindow? effWindow = null;
        ReviewLinkedBand? effBand = null;
        string? effChannel = null;
        string? blockingReason = null;

        if (requestedScope.HasFlag(LinkFieldScope.TimeWindow))
        {
            var (winOutcome, resolvedWin, winBlock) = EvaluateTimeWindow(
                targetPanelId, snapshot, runtime, inheritBand: requestedScope.HasFlag(LinkFieldScope.FrequencyBand));
            outcomes.Add(winOutcome);
            effWindow = resolvedWin;
            blockingReason ??= winBlock;
        }
        else
        {
            outcomes.Add(new("时间窗", LinkFieldResolutionStatus.Independent, "保持目标独立时间窗", "未勾选时间跟随"));
        }

        if (requestedScope.HasFlag(LinkFieldScope.FrequencyBand))
        {
            var (bandOutcome, resolvedBand, bandBlock) = EvaluateBand(targetPanelId, snapshot, runtime);
            outcomes.Add(bandOutcome);
            effBand = resolvedBand;
            blockingReason ??= bandBlock;
        }
        else
        {
            outcomes.Add(new("频段", LinkFieldResolutionStatus.Independent, "保持目标独立频段", "未勾选频段跟随"));
        }

        if (requestedScope.HasFlag(LinkFieldScope.FocusChannel))
        {
            var (chOutcome, resolvedCh, chBlock) = EvaluateChannel(targetPanelId, snapshot, runtime);
            outcomes.Add(chOutcome);
            effChannel = resolvedCh;
            blockingReason ??= chBlock;
        }
        else
        {
            outcomes.Add(new("通道", LinkFieldResolutionStatus.Independent, "保持目标独立通道", "未勾选通道跟随"));
        }

        if (!string.IsNullOrEmpty(blockingReason))
            return new(targetPanelId, runtime.DisplayName, LinkTargetDecision.Blocked, outcomes, blockingReason, false, blockingReason, null, null, null, string.Empty);

        var targetDigest = ComputeTargetDigest(targetPanelId, snapshot, effWindow, effBand, effChannel);
        var decision = DetermineDecision(targetPanelId, runtime, outcomes, effWindow, effBand, effChannel, targetDigest);
        var summary = string.Join(" · ", outcomes.Select(o => $"{o.FieldName}:{o.EffectiveSummary}"));
        return new(targetPanelId, runtime.DisplayName, decision, outcomes, summary, true, null, effWindow, effBand, effChannel, targetDigest);
    }

    // Five complete epochs, matching the connectivity service's 5-cycle / 2 s rule.
    internal static double ConnectivityEpochSeconds(string? band) =>
        string.Equals(band, "delta", StringComparison.OrdinalIgnoreCase) ? 5d : 2d;

    internal static string? ConnectivityWindowError(string? band, double span)
    {
        var min = 5 * ConnectivityEpochSeconds(band);
        return span < min - 1e-9 || span > 300
            ? $"静态功能连接当前频段需要 {min:F0}–300 s，至少包含 5 个完整分段（当前 {span:F3} s）。"
            : null;
    }

    private static (LinkFieldOutcome Outcome, ReviewLinkedWindow? Window, string? BlockReason) EvaluateTimeWindow(
        string targetPanelId, ReviewAnalysisLinkSnapshot snapshot, ReviewLinkTargetRuntimeInfo runtime, bool inheritBand)
    {
        var w = snapshot.Window;
        if (!w.IsValid)
            return (new("时间窗", LinkFieldResolutionStatus.Blocked, "无效区间", "来源时间窗无效。"), null, "来源时间窗无效。");
        if (runtime.RecordingDurationSeconds > 0 && w.EndSeconds > runtime.RecordingDurationSeconds + 0.05d)
            return (new("时间窗", LinkFieldResolutionStatus.Blocked, w.RangeLabel, $"超出录音长度 {runtime.RecordingDurationSeconds:F1} s"), null, $"请求区间超出录音时长 {runtime.RecordingDurationSeconds:F1} s，请显式调整窗口。");

        var span = w.DurationSeconds;
        var effectiveFiveBand = (inheritBand ? MatchStandardFiveBandId(snapshot.Band) : null)
            ?? runtime.CurrentBandId?.Trim().ToLowerInvariant();
        switch (targetPanelId)
        {
            case "source_localization":
                if (!runtime.SourceLocalizationGateAvailable)
                    return (new("时间窗", LinkFieldResolutionStatus.Blocked, "门禁未开放", runtime.SourceLocalizationGateReason ?? "模板源定位门禁未通过"), null, runtime.SourceLocalizationGateReason ?? "模板源定位门禁未通过。");
                if (span < 4.0d || span > 60.0d)
                    return (new("时间窗", LinkFieldResolutionStatus.Blocked, w.RangeLabel, "源定位要求 4–60 s 区间，请显式改窗（禁止偷换窗口）"), null, $"3D 源定位要求 4–60 s 区间（当前 {span:F1} s），请在上方显式调整窗口。");
                var slBandId = (inheritBand && snapshot.Band is { HasExplicitBounds: true } b &&
                    TryMapSourceLocalizationBand(b.BandId, b.LowHz!.Value, b.HighHz!.Value, out var mappedId, out _))
                    ? mappedId
                    : runtime.CurrentBandId?.Trim().ToLowerInvariant();
                if (slBandId is "delta" or "theta")
                {
                    var minBandS = slBandId == "delta" ? 10.0d : 5.0d;
                    if (span < minBandS)
                        return (new("时间窗", LinkFieldResolutionStatus.Blocked, w.RangeLabel, $"{slBandId} 频段至少需要 {minBandS:F0} s"), null, $"3D 源定位 {slBandId} 频段至少需要 {minBandS:F0} s 有效窗口（当前 {span:F1} s）。");
                }
                return (new("时间窗", LinkFieldResolutionStatus.Applied, w.RangeLabel, "锁定整窗半开区间 [start,end)，脱离播放游标"), w, null);

            case "specparam" when span < 4.0d:
                return (new("时间窗", LinkFieldResolutionStatus.Blocked, w.RangeLabel, "Specparam 至少需要 4 s"), null, $"Specparam 至少需要 4.0 s（当前 {span:F1} s）。");
            case "connectivity":
                if (ConnectivityWindowError(effectiveFiveBand, span) is { } error)
                    return (new("时间窗", LinkFieldResolutionStatus.Blocked, w.RangeLabel, error), null, error);
                var epoch = ConnectivityEpochSeconds(effectiveFiveBand);
                var used = Math.Floor((span + 1e-9) / epoch) * epoch;
                var label = span - used > 1e-9
                    ? $"请求 {w.RangeLabel}，完整分段预计使用 {w.StartSeconds:F3}–{w.StartSeconds + used:F3} s，末尾 {span - used:F3} s 不参与"
                    : w.RangeLabel;
                return (new("时间窗", LinkFieldResolutionStatus.Applied, label, "按完整分段计算，以返回的实际窗口为准"), w, null);
            case "dynamic_connectivity":
                var dynWinMin = Math.Max(5 * ConnectivityEpochSeconds(effectiveFiveBand), runtime.SlidingWindowSeconds);
                var dynTotalMin = dynWinMin + Math.Max(1.0d, runtime.SlidingStepSeconds);
                if (span < dynTotalMin)
                    return (new("时间窗", LinkFieldResolutionStatus.Blocked, w.RangeLabel, $"动态连接至少需 {dynTotalMin:F0} s（≥2 滑窗）"), null, $"动态连接至少需要 {dynTotalMin:F0} s 以形成 2 个以上滑窗（当前 {span:F1} s）。");
                return (new("时间窗", LinkFieldResolutionStatus.Applied, w.RangeLabel, $"锁定区间（滑窗 {runtime.SlidingWindowSeconds:F0}s / 步长 {runtime.SlidingStepSeconds:F0}s 独立）"), w, null);
            case "envelope_cap" or "gaussian_hmm" when span < 30.0d:
                return (new("时间窗", LinkFieldResolutionStatus.Blocked, w.RangeLabel, "至少需要 30 s 区间"), null, $"{runtime.DisplayName} 至少需要 30 s 有效区间（当前 {span:F1} s）。");
            case "entropy" when span < 20.0d:
                return (new("时间窗", LinkFieldResolutionStatus.Blocked, w.RangeLabel, "熵值地图至少需要 20 s"), null, $"熵值复杂度地图至少需要 20 s（当前 {span:F1} s）。");
            case "microstates" or "pac" when span < 10.0d:
                return (new("时间窗", LinkFieldResolutionStatus.Blocked, w.RangeLabel, "至少需要 10 s 区间"), null, $"{runtime.DisplayName} 至少需要 10 s（当前 {span:F1} s）。");
            case "psd" or "rbp" or "stft":
                return (new("时间窗", LinkFieldResolutionStatus.Applied, w.RangeLabel, "按指定区间请求结果，输入一致时可复用缓存"), w, null);
            default:
                return (new("时间窗", LinkFieldResolutionStatus.Applied, w.RangeLabel, "锁定来源时间窗"), w, null);
        }
    }

    private static (LinkFieldOutcome Outcome, ReviewLinkedBand? Band, string? BlockReason) EvaluateBand(
        string targetPanelId, ReviewAnalysisLinkSnapshot snapshot, ReviewLinkTargetRuntimeInfo runtime)
    {
        var band = snapshot.Band;
        if (band is null)
            return (new("频段", LinkFieldResolutionStatus.Independent, "未指定来源频段", "保持目标自身频段"), null, null);

        switch (targetPanelId)
        {
            case "source_localization":
                if (band.IsPeakCandidateOnly)
                {
                    var pkMsg = string.Create(CultureInfo.InvariantCulture, $"已选候选峰 {band.PeakCenterHz:F1} Hz，请先补充频段上下界。");
                    return (new LinkFieldOutcome("频段", LinkFieldResolutionStatus.Blocked, $"{band.PeakCenterHz:F1} Hz 候选峰", pkMsg), null, pkMsg);
                }
                if (!band.HasExplicitBounds)
                    return (new LinkFieldOutcome("频段", LinkFieldResolutionStatus.Independent, "保持当前频段", "来源未指定显式上下界"), null, null);
                if (!TryMapSourceLocalizationBand(band.BandId, band.LowHz!.Value, band.HighHz!.Value, out var mappedId, out var err))
                    return (new LinkFieldOutcome("频段", LinkFieldResolutionStatus.Blocked, band.Label, err), null, err);
                return (new LinkFieldOutcome("频段", LinkFieldResolutionStatus.Applied, $"{band.LowHz:0.##}–{band.HighHz:0.##} Hz ({mappedId})", "应用滤波通带与整窗 RMS 估计"), band with { BandId = mappedId }, null);

            case "psd" or "rbp":
                var stdId = MatchStandardFiveBandId(band);
                return stdId is not null
                    ? (new LinkFieldOutcome("频段", LinkFieldResolutionStatus.Applied, $"地形图 {stdId}", "仅更新地形图/观察频带，Welch 与 RBP 分母独立"), band with { BandId = stdId }, null)
                    : (new LinkFieldOutcome("频段", LinkFieldResolutionStatus.Independent, "保持当前频带", "仅预设五频段可映射至地形图，Welch/RBP 分母独立"), null, null);

            case "stft":
                return (new("频段", LinkFieldResolutionStatus.Independent, "固定 1–50 Hz", "STFT 时频图保留自身 1–50 Hz 与窗长参数"), null, null);

            case "specparam":
                var desc = band.PeakCenterHz is double pk
                    ? string.Create(CultureInfo.InvariantCulture, $"保留宽频拟合域（参考峰 {pk:F1} Hz）")
                    : "保留宽频拟合域（2–40 Hz）";
                return (new("频段", LinkFieldResolutionStatus.Independent, desc, "不拿窄带替代 Specparam 拟合域与峰宽质量门"), null, null);

            case "pac":
                return (new("频段", LinkFieldResolutionStatus.Independent, "保留双频网格", "单频段不覆盖相位/幅值双频网格与 BH-FDR 校正族"), null, null);

            case "entropy":
                return (new("频段", LinkFieldResolutionStatus.Unsupported, "固定 1–40 Hz 谱熵", "排列熵(order=3,delay=1)与谱熵(1–40 Hz)不继承窄带"), null, null);

            case "microstates":
                if (band.HasExplicitBounds && Math.Abs(band.LowHz!.Value - 2.0d) < 1e-9 && Math.Abs(band.HighHz!.Value - 20.0d) < 1e-9)
                    return (new("频段", LinkFieldResolutionStatus.Applied, "2–20 Hz", "匹配微状态 2–20 Hz 滤波档"), band with { BandId = "2-20" }, null);
                if (band.HasExplicitBounds && Math.Abs(band.LowHz!.Value - 1.0d) < 1e-9 && Math.Abs(band.HighHz!.Value - 40.0d) < 1e-9)
                    return (new("频段", LinkFieldResolutionStatus.Applied, "1–40 Hz", "匹配微状态 1–40 Hz 滤波档"), band with { BandId = "1-40" }, null);
                return (new("频段", LinkFieldResolutionStatus.Independent, "保持微状态滤波档", "微状态仅支持 2–20 / 1–40 Hz，保留原设置"), null, null);

            default:
                if (band.IsPeakCandidateOnly)
                    return (new("频段", LinkFieldResolutionStatus.Unsupported, $"{band.PeakCenterHz:F1} Hz 候选峰", "需先确定标准频段边界"), null, null);
                var netBand = MatchStandardFiveBandId(band);
                if (netBand is null)
                    return (new("频段", LinkFieldResolutionStatus.Unsupported, band.Label, "仅支持 Delta/Theta/Alpha/Beta/Gamma 五频段"), null, null);
                var preset = StandardFiveBands.First(x => x.Id == netBand);
                return (new("频段", LinkFieldResolutionStatus.Applied, preset.Label, "映射至标准频段（度量/状态数独立）"), new(preset.Id, preset.LowHz, preset.HighHz, null, "bandpass", preset.Label), null);
        }
    }

    private static (LinkFieldOutcome Outcome, string? Channel, string? BlockReason) EvaluateChannel(
        string targetPanelId, ReviewAnalysisLinkSnapshot snapshot, ReviewLinkTargetRuntimeInfo runtime)
    {
        var ch = snapshot.FocusChannel?.Trim();
        if (string.IsNullOrWhiteSpace(ch))
            return (new("通道", LinkFieldResolutionStatus.Independent, "未指定焦点通道", "保持目标默认展示"), null, null);

        if (targetPanelId == "source_localization")
            return (new("通道", LinkFieldResolutionStatus.Independent, $"{ch}（仅观察）· 19 导 CAR 求解", $"{ch} 仅作观察焦点，禁止单导反演；求解固定使用有效 19 导与平均参考投影"), null, null);

        if (targetPanelId is "connectivity" or "dynamic_connectivity" or "envelope_cap" or "gaussian_hmm" or "microstates")
            return (new("通道", LinkFieldResolutionStatus.Independent, $"全皮层通道 ({runtime.CorticalChannels.Count} 导)", "多导联全脑分析不使用单导焦点覆盖求解通道集"), null, null);

        var matched = runtime.AvailableChannels.FirstOrDefault(c => string.Equals(c, ch, StringComparison.OrdinalIgnoreCase))
            ?? runtime.AvailableChannels.FirstOrDefault(c => string.Equals(StripRefSuffix(c), StripRefSuffix(ch), StringComparison.OrdinalIgnoreCase));
        if (matched is null)
            return (new("通道", LinkFieldResolutionStatus.Unsupported, $"未匹配 {ch}", $"目标有效通道中无 {ch}，禁止静默跳回 Fp1"), null, null);

        var reason = targetPanelId is "psd" or "specparam" or "entropy"
            ? "仅切换观察焦点通道（不重算底层结果）"
            : "切换单导计算通道";
        return (new("通道", LinkFieldResolutionStatus.Applied, matched, reason), matched, null);
    }

    private static LinkTargetDecision DetermineDecision(
        string targetPanelId,
        ReviewLinkTargetRuntimeInfo runtime,
        IReadOnlyList<LinkFieldOutcome> outcomes,
        ReviewLinkedWindow? effWindow,
        ReviewLinkedBand? effBand,
        string? effChannel,
        string targetDigest)
    {
        if (runtime.HasExistingResult && string.Equals(runtime.LastInputDigest, targetDigest, StringComparison.Ordinal))
            return LinkTargetDecision.ReuseResult;

        if (targetPanelId is "psd" or "rbp")
        {
            var sameWin = effWindow is null || (runtime.CurrentLockedStartSeconds is double s && runtime.CurrentLockedEndSeconds is double e &&
                Math.Abs(s - effWindow.StartSeconds) < 1e-9 && Math.Abs(e - effWindow.EndSeconds) < 1e-9);
            if (sameWin) return LinkTargetDecision.UpdateDisplayOnly;
        }
        if (targetPanelId is "specparam" or "entropy")
        {
            var sameWin = effWindow is null || (runtime.HasExistingResult && runtime.CurrentLockedStartSeconds is double s && runtime.CurrentLockedEndSeconds is double e &&
                Math.Abs(s - effWindow.StartSeconds) < 1e-9 && Math.Abs(e - effWindow.EndSeconds) < 1e-9);
            if (sameWin && outcomes.Any(o => o.FieldName == "通道" && o.Status == LinkFieldResolutionStatus.Applied))
                return LinkTargetDecision.UpdateDisplayOnly;
        }

        return LinkTargetDecision.RecomputeRequired;
    }

    private static bool TryMapSourceLocalizationBand(
        string? bandId, double lowHz, double highHz, out string mappedId, out string error)
    {
        mappedId = "custom";
        error = string.Empty;
        if (!double.IsFinite(lowHz) || !double.IsFinite(highHz) || lowHz < 0.5d || highHz > 45.0d)
        {
            error = "3D 源定位频段需在 0.5–45.0 Hz 范围内（避免 50 Hz 陷波失真）。";
            return false;
        }
        if (highHz - lowHz < 1.0d)
        {
            error = "高频截止必须比低频截止至少高 1.0 Hz。";
            return false;
        }
        var preset = SourceLocalizationBandOptions.Presets.FirstOrDefault(p =>
            !p.IsCustom && Math.Abs(p.LowHz - lowHz) < 1e-9 && Math.Abs(p.HighHz - highHz) < 1e-9);
        mappedId = preset?.Id ?? "custom";
        return true;
    }

    private static string? MatchStandardFiveBandId(ReviewLinkedBand? band)
    {
        if (band is null) return null;
        if (!band.HasExplicitBounds && !string.IsNullOrWhiteSpace(band.BandId))
        {
            var id = band.BandId.Trim().ToLowerInvariant();
            if (id is "delta" or "theta" or "alpha" or "beta" or "gamma") return id;

        }
        if (!band.HasExplicitBounds) return null;
        var match = StandardFiveBands.FirstOrDefault(b =>
            Math.Abs(b.LowHz - band.LowHz!.Value) <= 1e-9 && Math.Abs(b.HighHz - band.HighHz!.Value) <= 1e-9);
        return match.Id;
    }

    private static string StripRefSuffix(string name)
    {
        var trimmed = name.Trim();
        foreach (var suffix in new[] { "-REF", "-AVG", "-A1", "-A2", "-M1", "-M2", "-CZ" })
        {
            if (trimmed.EndsWith(suffix, StringComparison.OrdinalIgnoreCase) && trimmed.Length > suffix.Length)
                return trimmed[..^suffix.Length].Trim();
        }
        return trimmed;
    }

    private static string ComputeTargetDigest(
        string targetPanelId,
        ReviewAnalysisLinkSnapshot snapshot,
        ReviewLinkedWindow? window,
        ReviewLinkedBand? band,
        string? channel)
    {
        var raw = string.Join("|",
            targetPanelId,
            snapshot.RecordingId,
            snapshot.SourceSha256,
            snapshot.MontageId,
            snapshot.SelectedReference,
            snapshot.PreprocessingIdentity,
            window is null ? "-" : $"{window.StartSeconds:R}:{window.EndSeconds:R}",
            band is null ? "-" : $"{band.BandId}:{band.LowHz:R}:{band.HighHz:R}",
            targetPanelId is "stft" or "pac" or "rbp" ? (channel ?? "-") : "-");
        return Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(raw))).ToLowerInvariant();
    }

    private static ReviewLinkTargetPreview Blocked(string targetPanelId, string displayName, string reason) =>
        new(targetPanelId, displayName, LinkTargetDecision.Blocked,
            [new("科学门禁", LinkFieldResolutionStatus.Blocked, "已阻断", reason)],
            reason, false, reason, null, null, null, string.Empty);
}
