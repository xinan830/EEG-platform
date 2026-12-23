namespace BrainPlatform.Desktop.Modules.Review.Analysis;

public enum ReviewPanelExecutionMode
{
    FullRunLookup,
    OnDemandWindow,
    IntervalState,
}

public enum ReviewPanelInteractionClass
{
    LookupFollow,
    WindowedManualOrFollow,
}

public enum ReviewCursorDispatchEvent
{
    Selected,
    DragCompleted,
    PlaybackAdvanced,
    DragPreview,
    Paused,
    LinkApplied,
}

/// <summary>
/// Single source of truth mapping panel execution semantics to the two-class
/// user interaction contract (LookupFollow vs WindowedManualOrFollow).
/// </summary>
public static class ReviewPanelCursorPolicy
{
    internal sealed record Capability(string Id, ReviewPanelExecutionMode Mode,
        bool Linkable = false, bool Standalone = false);

    private static Capability Solver(string id, bool state = false) =>
        new(id, state ? ReviewPanelExecutionMode.IntervalState : ReviewPanelExecutionMode.OnDemandWindow,
            Linkable: true, Standalone: true);

    private static readonly Capability[] Panels =
    [
        new("psd", ReviewPanelExecutionMode.FullRunLookup, Linkable: true),
        new("rbp", ReviewPanelExecutionMode.FullRunLookup, Linkable: true),
        new("stft", ReviewPanelExecutionMode.FullRunLookup, Linkable: true),
        Solver("specparam"), Solver("source_localization"), Solver("connectivity"),
        Solver("dynamic_connectivity", state: true), Solver("envelope_cap", state: true),
        Solver("gaussian_hmm", state: true), Solver("entropy"), Solver("microstates", state: true),
        Solver("pac"),
        new("sleep_staging", ReviewPanelExecutionMode.FullRunLookup, Standalone: true),
        .. new[] { "spectral-values", "custom-frequency-inspection", "faa", "iapf", "brainbeat",
            "theta_beta", "meditation_feedback", "fatigue_index", "brainbeat_individualized", "cortical_hai" }
            .Select(id => new Capability(id, ReviewPanelExecutionMode.FullRunLookup))
    ];

    private static readonly Dictionary<string, Capability> ById =
        Panels.ToDictionary(p => p.Id, StringComparer.Ordinal);

    internal static IReadOnlyList<string> LinkTargets { get; } =
        Array.AsReadOnly(Panels.Where(p => p.Linkable).Select(p => p.Id).ToArray());

    internal static bool IsStandalone(string id) => ById.TryGetValue(id, out var panel) && panel.Standalone;

    internal static Capability Require(string? id) =>
        id is not null && ById.TryGetValue(id, out var panel) ? panel :
            throw new ArgumentException($"未注册的回溯面板：{id}", nameof(id));

    public static bool IsIntervalStatePanel(string? algorithmId) =>
        algorithmId != null && ById.GetValueOrDefault(algorithmId)?.Mode == ReviewPanelExecutionMode.IntervalState;

    public static bool IsOnDemandWindowPanel(string? algorithmId) =>
        algorithmId != null && ById.GetValueOrDefault(algorithmId)?.Mode == ReviewPanelExecutionMode.OnDemandWindow;

    public static bool IsWindowedSolverPanel(string? algorithmId) =>
        IsOnDemandWindowPanel(algorithmId) || IsIntervalStatePanel(algorithmId);

    public static ReviewPanelExecutionMode ResolveExecutionMode(string? algorithmId, bool isExplicitWindowLocked)
    {
        var panel = Require(algorithmId);
        return isExplicitWindowLocked && panel.Linkable && panel.Mode == ReviewPanelExecutionMode.FullRunLookup
            ? ReviewPanelExecutionMode.OnDemandWindow : panel.Mode;
    }

    public static ReviewPanelInteractionClass ResolveInteractionClass(ReviewPanelExecutionMode mode) =>
        mode == ReviewPanelExecutionMode.FullRunLookup
            ? ReviewPanelInteractionClass.LookupFollow
            : ReviewPanelInteractionClass.WindowedManualOrFollow;

    public static bool IsCursorOutsideResultRange(
        double cursorSeconds,
        double resultStartSeconds,
        double resultEndSeconds)
    {
        if (!double.IsFinite(cursorSeconds) || !double.IsFinite(resultStartSeconds) ||
            !double.IsFinite(resultEndSeconds) || resultEndSeconds <= resultStartSeconds)
            return false;
        return cursorSeconds < resultStartSeconds || cursorSeconds >= resultEndSeconds;
    }

    public static bool IsCursorDriftedFromWindowCenter(
        double cursorSeconds,
        double resultStartSeconds,
        double resultEndSeconds,
        double toleranceSeconds = 0.25d)
    {
        if (!double.IsFinite(cursorSeconds) || !double.IsFinite(resultStartSeconds) ||
            !double.IsFinite(resultEndSeconds) || resultEndSeconds <= resultStartSeconds)
            return false;
        var center = (resultStartSeconds + resultEndSeconds) * 0.5d;
        return Math.Abs(cursorSeconds - center) > toleranceSeconds;
    }

    public static string FormatExpiredBannerText(
        double cursorSeconds,
        double resultStartSeconds,
        double resultEndSeconds) =>
        $"结果已过期 · 游标 {cursorSeconds:F1} s 已离开计算区间 {resultStartSeconds:F1}–{resultEndSeconds:F1} s";

    public static string FormatPlaybackDeferredBannerText(
        double cursorSeconds,
        double resultStartSeconds,
        double resultEndSeconds) =>
        $"播放中暂不重算（当前显示 {resultStartSeconds:F1}–{resultEndSeconds:F1} s）· 暂停后将按 {cursorSeconds:F1} s 自动更新";
}
