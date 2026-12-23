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

/// <summary>
/// Single source of truth mapping panel execution semantics to the two-class
/// user interaction contract (LookupFollow vs WindowedManualOrFollow).
/// </summary>
public static class ReviewPanelCursorPolicy
{
    public static bool IsIntervalStatePanel(string? algorithmId) =>
        algorithmId is "microstates" or "dynamic_connectivity" or "envelope_cap" or "gaussian_hmm";

    public static bool IsOnDemandWindowPanel(string? algorithmId) =>
        algorithmId is "connectivity" or "specparam" or "entropy" or "pac" or "source_localization";

    public static bool IsWindowedSolverPanel(string? algorithmId) =>
        IsOnDemandWindowPanel(algorithmId) || IsIntervalStatePanel(algorithmId);

    public static ReviewPanelExecutionMode ResolveExecutionMode(string? algorithmId, bool isExplicitWindowLocked)
    {
        if (IsOnDemandWindowPanel(algorithmId))
            return ReviewPanelExecutionMode.OnDemandWindow;
        if (IsIntervalStatePanel(algorithmId))
            return ReviewPanelExecutionMode.IntervalState;
        if (algorithmId is "psd" or "rbp" or "stft")
            return isExplicitWindowLocked
                ? ReviewPanelExecutionMode.OnDemandWindow
                : ReviewPanelExecutionMode.FullRunLookup;
        return ReviewPanelExecutionMode.FullRunLookup;
    }

    public static ReviewPanelInteractionClass ResolveInteractionClass(ReviewPanelExecutionMode mode) =>
        mode == ReviewPanelExecutionMode.FullRunLookup
            ? ReviewPanelInteractionClass.LookupFollow
            : ReviewPanelInteractionClass.WindowedManualOrFollow;

    public static bool IsCursorOutsideResultRange(
        double cursorSeconds,
        double resultStartSeconds,
        double resultEndSeconds,
        double toleranceSeconds = 0.05d)
    {
        if (!double.IsFinite(cursorSeconds) || !double.IsFinite(resultStartSeconds) ||
            !double.IsFinite(resultEndSeconds) || resultEndSeconds <= resultStartSeconds)
            return false;
        return cursorSeconds < resultStartSeconds - toleranceSeconds ||
               cursorSeconds > resultEndSeconds + toleranceSeconds;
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
