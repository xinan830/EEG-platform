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
        ResultState == ReviewResultState.Expired;
    public string DispatchNotice => DispatchFailed ? $"计算失败 · {dispatchFailure} · 请重试" :
        PlaybackDeferred && CanUnlinkTime ? "播放中暂不重算 · 暂停后跟随主游标更新" :
        IsStale ? "分析输入已更改，当前结果不可用。" : ExpiredBannerText;

    internal void UpdateLinkedPlayback(bool playing)
    {
        var defer = playing && IsLinkedCursorDriven;
        if (PlaybackDeferred == defer) return;
        PlaybackDeferred = defer;
        RaiseDispatchState();
    }

    private string? dispatchFailure;
    public bool DispatchFailed => dispatchFailure != null;
    internal void ReportDispatchFailure(string reason)
    {
        dispatchFailure = string.IsNullOrWhiteSpace(reason) ? "未返回有效窗口" : reason;
        RaiseDispatchState();
    }

    internal void ClearDispatchFailure()
    {
        if (!DispatchFailed) return;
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
