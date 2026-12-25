using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Analysis;

public enum ReviewResultState
{
    Idle, Computing, Ready, Deferred, Expired, Failed
}

public sealed partial class ReviewAnalysisCardViewModel
{
    // A time lock is independent of result availability: a frozen panel can
    // still be computing, ready, or in need of retry.
    public ReviewResultState ResultState =>
        IsPanelLoading || IsAnalysisLoading ? ReviewResultState.Computing :
        DispatchFailed ? ReviewResultState.Failed :
        PlaybackDeferred ? ReviewResultState.Deferred :
        IsStale || IsCursorResultExpired ? ReviewResultState.Expired :
        HasComputedWindowRange || IsAnalysisTargetDisplayed || owner.HasPresentedLookup(this)
            ? ReviewResultState.Ready : ReviewResultState.Idle;

    internal CancellationTokenSource? RebindCancellation { get; set; }
    internal bool AwaitingTopomap { get; set; }
    internal bool PlaybackDeferred { get; private set; }
    public bool ShowDispatchNotice => ResultState is ReviewResultState.Failed or ReviewResultState.Deferred ||
        ResultState == ReviewResultState.Expired ||
        ResultState != ReviewResultState.Computing && ReviewInputNotice.ForWindow(CurrentWindow) != null;
    public string DispatchNotice => DispatchFailed ? dispatchFailure ?? TopomapFailure! :
        PlaybackDeferred && CanUnlinkTime ? "播放中暂不重算 · 暂停后跟随主游标更新" :
        IsStale ? "分析输入已更改，当前结果不可用。" :
        IsCursorResultExpired ? ExpiredBannerText : ReviewInputNotice.ForWindow(CurrentWindow) ?? ExpiredBannerText;

    internal void UpdateLinkedPlayback(bool playing)
    {
        var defer = playing && IsLinkedCursorDriven;
        if (PlaybackDeferred == defer) return;
        PlaybackDeferred = defer;
        RaiseDispatchState();
    }

    private string? dispatchFailure;
    internal string? TopomapFailure { get; private set; }
    public bool DispatchFailed => dispatchFailure != null || TopomapFailure != null;

    // The map may fail independently of the numeric result for the same window.
    internal void SetTopomapFailure(string? reason)
    {
        if (TopomapFailure == reason) return;
        TopomapFailure = reason;
        RaiseDispatchState();
    }
    internal void ReportDispatchFailure(Exception error)
    {
        var code = error switch
        {
            AlgorithmApiException api => api.Code,
            ReviewInputMappingException mapping => mapping.Code,
            _ => null
        };
        if (ReviewInputNotice.FromCode(code, error.Message) is { } notice) ReportInputBlock(notice);
        else ReportDispatchFailure(error.Message);
    }

    internal void ReportDispatchFailure(string reason) =>
        ReportInputBlock($"计算失败 · {(string.IsNullOrWhiteSpace(reason) ? "未返回有效窗口" : reason)} · 请重试");

    internal void ReportInputBlock(string reason)
    {
        dispatchFailure = reason;
        RaiseDispatchState();
    }

    internal void ClearDispatchFailure()
    {
        if (dispatchFailure == null) return;
        dispatchFailure = null;
        RaiseDispatchState();
    }

    private void RaiseDispatchState()
    {
        RaisePropertyChanged(nameof(DispatchFailed));
        RaisePropertyChanged(nameof(ResultState));
        RaisePropertyChanged(nameof(ShowDispatchNotice));
        RaisePropertyChanged(nameof(DispatchNotice));
    }

    private int activeLoadingOperations;
    private string loadingMessage = string.Empty;

    public bool IsPanelLoading => activeLoadingOperations > 0;
    public string LoadingMessage => loadingMessage;

    internal IDisposable BeginLoading(string? message = null)
    {
        var wasLoading = activeLoadingOperations > 0;
        activeLoadingOperations++;
        if (!string.IsNullOrWhiteSpace(message) && !string.Equals(loadingMessage, message, StringComparison.Ordinal))
        {
            loadingMessage = message;
            RaisePropertyChanged(nameof(LoadingMessage));
        }
        if (!wasLoading) RaisePropertyChanged(nameof(IsPanelLoading));
        RaiseDispatchState();
        return new LoadingScope(this);
    }

    private void EndLoading()
    {
        if (activeLoadingOperations <= 0) return;
        activeLoadingOperations--;
        if (activeLoadingOperations == 0)
        {
            if (loadingMessage.Length > 0)
            {
                loadingMessage = string.Empty;
                RaisePropertyChanged(nameof(LoadingMessage));
            }
            RaisePropertyChanged(nameof(IsPanelLoading));
            RaiseDispatchState();
        }
    }

    internal void ClearLoading()
    {
        var wasLoading = activeLoadingOperations > 0;
        var hadMessage = loadingMessage.Length > 0;
        activeLoadingOperations = 0;
        loadingMessage = string.Empty;
        if (hadMessage) RaisePropertyChanged(nameof(LoadingMessage));
        if (wasLoading) RaisePropertyChanged(nameof(IsPanelLoading));
        RaiseDispatchState();
    }

    private sealed class LoadingScope(ReviewAnalysisCardViewModel owner) : IDisposable
    {
        private int disposed;

        public void Dispose()
        {
            if (Interlocked.Exchange(ref disposed, 1) == 0)
                owner.EndLoading();
        }
    }
}
