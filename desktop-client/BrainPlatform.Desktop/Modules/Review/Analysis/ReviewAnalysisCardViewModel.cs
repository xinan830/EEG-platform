using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using BrainPlatform.Desktop.Shared.Controls.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.Analysis;

/// <summary>Per-open-panel state, binding ownership, and scoped bindings for Review panels.</summary>
public sealed partial class ReviewAnalysisCardViewModel : ObservableObject
{
    private readonly RecordingReviewViewModel owner;
    private readonly ReviewAlgorithmPanelRegistration? registration;
    private double startSeconds;
    private string preparationText = "算法未准备。";
    private bool isStale;
    private bool isFloating;
    private bool isMaximized;
    private bool isFocused;
    private ReviewTargetLinkState? linkState;
    private bool followCursor;
    internal string? AppliedResultDigest { get; set; }
    internal ReviewWindowInputs? RequestedInputs { get; set; }
    internal ReviewLinkedWindow? CompletedWindow { get; private set; }
    internal ReviewLinkedWindow? RequestedRange { get; set; }
    private bool isCursorResultExpired;
    private string expiredBannerText = string.Empty;

    internal ReviewAnalysisCardViewModel(
        RecordingReviewViewModel owner,
        string algorithmId,
        string displayName,
        ReviewAnalysisPanelKind panelKind,
        ReviewAlgorithmPanelRegistration? registration,
        ReviewAnalysisCoordinator coordinator,
        double startSeconds)
    {
        this.owner = owner;
        AlgorithmId = ReviewPanelCursorPolicy.Require(algorithmId).Id;
        DisplayName = displayName;
        PanelKind = panelKind;
        this.registration = registration;
        Coordinator = coordinator;
        this.startSeconds = startSeconds;
        RecomputeCommand = new AsyncRelayCommand(() => owner.RetryPanelAsync(this), owner.ReportAnalysisCommandError);
        CloseAnalysisCommand = new AsyncRelayCommand(() => owner.CloseAnalysisAsync(AlgorithmId), owner.ReportAnalysisCommandError);
        DockCommand = new RelayCommand(() => owner.ToggleFloatingSlot(AlgorithmId));
        MaximizeCommand = new RelayCommand(() => owner.ToggleMaximizeSlot(AlgorithmId));
        FocusCommand = new RelayCommand(() => owner.FocusAnalysisSlot(AlgorithmId));
        LinkCommand = new RelayCommand(() => owner.RequestOpenLinkDialog(AlgorithmId), () => owner.IsCrossPanelLinkingEnabled && ReviewLinkCapabilities.IsLinkablePanel(AlgorithmId));
        UnlinkTimeCommand = new AsyncRelayCommand(() => owner.UnlinkTargetFieldAsync(AlgorithmId, LinkFieldScope.TimeWindow), owner.ReportAnalysisCommandError);
        UnlinkBandCommand = new AsyncRelayCommand(() => owner.UnlinkTargetFieldAsync(AlgorithmId, LinkFieldScope.FrequencyBand), owner.ReportAnalysisCommandError);
        UnlinkChannelCommand = new AsyncRelayCommand(() => owner.UnlinkTargetFieldAsync(AlgorithmId, LinkFieldScope.FocusChannel), owner.ReportAnalysisCommandError);
        UnlinkAllCommand = new AsyncRelayCommand(() => owner.UnlinkTargetAsync(AlgorithmId), owner.ReportAnalysisCommandError);
    }

    public string AlgorithmId { get; }
    public string SourceAlgorithmId => AlgorithmId is "spectral-values" or "custom-frequency-inspection" ? "psd" : AlgorithmId;
    public string DisplayName { get; }
    public ReviewAnalysisPanelKind PanelKind { get; }
    public ReviewAnalysisPanelKind ActiveAnalysisPanelKind => PanelKind;
    public ReviewAlgorithmPanelRegistration? Registration => registration;
    public bool IsBottomPreferred => false;
    public bool IsSpectralInspection => AlgorithmId is "spectral-values" or "custom-frequency-inspection";
    public bool IsConnectivity => AlgorithmId == RecordingReviewViewModel.ConnectivityPanelId;
    public bool IsSleepStaging => AlgorithmId == RecordingReviewViewModel.SleepStagingPanelId;
    public bool IsSpikeNet2Ied => AlgorithmId == RecordingReviewViewModel.SpikeNet2IedPanelId;
    public SpikeNet2ReviewViewModel SpikeNet2Analysis => owner.SpikeNet2Analysis;
    public RecordingReviewViewModel ReviewTimeline => owner;
    public bool IsMicrostates => AlgorithmId == RecordingReviewViewModel.MicrostatesPanelId;
    public bool IsSpecparam => AlgorithmId == RecordingReviewViewModel.SpecparamPanelId;
    public bool IsEntropy => AlgorithmId == RecordingReviewViewModel.EntropyPanelId;
    public bool IsPac => AlgorithmId == RecordingReviewViewModel.PacPanelId;
    public bool IsDynamicConnectivity => AlgorithmId == RecordingReviewViewModel.DynamicConnectivityPanelId;
    public bool IsEnvelopeCap => AlgorithmId == RecordingReviewViewModel.EnvelopeCapPanelId;
    public bool IsGaussianHmm => AlgorithmId == RecordingReviewViewModel.GaussianHmmPanelId;
    public bool IsSourceLocalization => AlgorithmId == RecordingReviewViewModel.SourceLocalizationPanelId;

    public string CardHeaderTitle => PanelKind switch
    {
        ReviewAnalysisPanelKind.Rbp => "RBP",
        ReviewAnalysisPanelKind.CorticalHai => "1/f · HAI",
        ReviewAnalysisPanelKind.SpectralValues => "频段数值",
        ReviewAnalysisPanelKind.CustomFrequencyInspection => "自定义频段",
        ReviewAnalysisPanelKind.Psd => "PSD",
        ReviewAnalysisPanelKind.Stft => "STFT",
        ReviewAnalysisPanelKind.Connectivity => "功能连接",
        ReviewAnalysisPanelKind.SleepStaging => "睡眠分期",
        ReviewAnalysisPanelKind.SpikeNet2Ied => "AI 癫痫样放电检测",
        ReviewAnalysisPanelKind.Microstates => "脑电微状态",
        ReviewAnalysisPanelKind.Specparam => "FOOOF 谱分解",
        ReviewAnalysisPanelKind.Entropy => "熵值复杂度地图",
        ReviewAnalysisPanelKind.Pac => "PAC 相位耦合",
        ReviewAnalysisPanelKind.DynamicConnectivity => "动态连接状态",
        ReviewAnalysisPanelKind.EnvelopeCap => "包络共激活模式 (CAP)",
        ReviewAnalysisPanelKind.GaussianHmm => "Gaussian-HMM",
        ReviewAnalysisPanelKind.SourceLocalization => "3D 源定位 (模板)",
        ReviewAnalysisPanelKind.Scalar => AlgorithmId switch
        {
            "faa" => "FAA",
            "iapf" => "IAPF",
            "theta_beta" => "Theta/Beta",
            "brainbeat" => "脑节律",
            "brainbeat_individualized" => "个体化 BrainBeat",
            _ => DisplayName,
        },
        _ => DisplayName,
    };

    internal ReviewAnalysisCoordinator Coordinator { get; }
    internal ReviewAnalysisBinding? Binding { get; set; }
    internal AnalysisRunRequest? ActiveRunRequest { get; set; }
    internal AnalysisRunRequest? UnlockedRbpRunRequest { get; set; }
    internal AnalysisRunRequest? UnlockedPsdRunRequest { get; set; }
    internal AnalysisRunRequest? UnlockedStftRunRequest { get; set; }
    internal string? UnlockedPsdScope { get; set; }
    internal ReviewAnalysisBinding? SpectralRbpBinding { get; set; }
    internal ReviewPlaybackBuffer<ReviewPreparedSpectralWindow>? SpectralPlaybackBuffer { get; set; }
    internal ReviewPreparedSpectralWindow? PreparedSpectralWindow { get; set; }
    internal CancellationTokenSource? SpectralWindowCancellation { get; set; }
    internal Task? SpectralWindowLoad { get; set; }
    internal long? PendingSpectralPlaybackSample { get; set; }
    internal long LastSpectralPlaybackSample { get; set; } = -1;
    internal bool SpectralSourcesLoading { get; set; }
    internal CancellationTokenSource? TopomapCancellation { get; set; }
    internal long TopomapRequestRevision;
    internal Task PendingTopomap { get; set; } = Task.CompletedTask;
    internal SemaphoreSlim PreparationGate { get; } = new(1, 1);
    internal CancellationTokenSource? PreparationCancellation { get; set; }
    internal long ConfigurationRevision;
    internal bool IsClosed { get; set; }

    public ICommand CloseAnalysisCommand { get; }
    public ICommand DockCommand { get; }
    public ICommand MaximizeCommand { get; }
    public ICommand FocusCommand { get; }
    public ICommand LinkCommand { get; }
    public ICommand UnlinkTimeCommand { get; }
    public ICommand UnlinkBandCommand { get; }
    public ICommand UnlinkChannelCommand { get; }
    public ICommand UnlinkAllCommand { get; }
    public ICommand RunSourceLocalizationCommand => owner.RunSourceLocalizationAnalysisCommand;

    public bool HasLinkBanner => owner.IsCrossPanelLinkingEnabled && linkState is { IsLinked: true };
    public string LinkBannerText => linkState is null ? string.Empty : owner.LinkCoordinator.BannerFor(linkState);
    public bool CanUnlinkTime => linkState?.HasLockedTime == true;
    public bool CanUnlinkBand => linkState?.HasLockedBand == true;
    public bool CanUnlinkChannel => linkState?.HasLockedChannel == true;
    public bool IsTimeWindowEditable => !(HasLinkBanner && CanUnlinkTime);
    public ReviewPanelExecutionMode ExecutionMode => owner.ResolveSlotExecutionMode(this);
    public ReviewPanelInteractionClass InteractionClass => ReviewPanelCursorPolicy.ResolveInteractionClass(ExecutionMode);
    public bool SupportsWindowCursorControl => ReviewPanelCursorPolicy.IsWindowedSolverPanel(AlgorithmId);
    public bool IsFollowCursorEnabled => SupportsWindowCursorControl && IsTimeWindowEditable;
    public ReviewTimeControl TimeControl => owner.LinkCoordinator.TimeControl(linkState);
    private bool IsLinkedCursorDriven => TimeControl == ReviewTimeControl.MainCursor;
    public bool DisplayFollowCursor
    {
        get => IsTimeWindowEditable ? FollowCursor : IsLinkedCursorDriven;
        set { if (IsFollowCursorEnabled) FollowCursor = value; }
    }
    public string FollowCursorToolTip => IsTimeWindowEditable
        ? "开启后点击波形或拖动游标松手自动重算（播放中不重算）"
        : IsLinkedCursorDriven ? "由联动组跟随主游标。解除时间联动后可单独控制。"
        : "已由联动锁定时间窗，解除时间锁定后可开启跟随游标";
    public ICommand RecomputeCommand { get; }
    public bool IsCursorResultExpired { get => isCursorResultExpired; private set => SetProperty(ref isCursorResultExpired, value); }
    public string ExpiredBannerText { get => expiredBannerText; private set => SetProperty(ref expiredBannerText, value); }

    public bool FollowCursor
    {
        get => followCursor;
        set
        {
            if (SetProperty(ref followCursor, value))
            {
                RaisePropertyChanged(nameof(DisplayFollowCursor));
                owner.OnSlotFollowCursorChanged(this, value);
            }
        }
    }

    internal void SetFollowCursorSilently(bool value)
    {
        if (followCursor == value) return;
        followCursor = value;
        RaisePropertyChanged(nameof(FollowCursor));
        RaisePropertyChanged(nameof(DisplayFollowCursor));
    }

    internal void SetComputedWindowRange(double startSeconds, double endSeconds, double currentCursorSeconds)
    {
        if (!double.IsFinite(startSeconds) || !double.IsFinite(endSeconds) || endSeconds <= startSeconds)
        {
            ClearComputedWindowRange();
            return;
        }
        ClearDispatchFailure();
        CompletedWindow = new(startSeconds, endSeconds, null, null, owner.AnalysisSampleRate, "已完成分析窗");
        UpdateCursorExpiration(currentCursorSeconds, owner.IsPlaying);
    }

    internal void ClearComputedWindowRange()
    {
        PlaybackDeferred = false;
        CompletedWindow = null;
        RequestedRange = null;
        RequestedInputs = null;
        AppliedResultDigest = null;
        IsCursorResultExpired = false;
        ExpiredBannerText = string.Empty;
        RaiseDispatchState();
    }

    internal bool HasComputedWindowRange => CompletedWindow is not null;

    internal bool NeedsCursorCatchUp(double cursorSeconds) =>
        SupportsWindowCursorControl && !CanUnlinkTime && owner.NeedsWindowRefresh(this, cursorSeconds);

    internal void UpdateCursorExpiration(double currentCursorSeconds, bool isPlaying = false)
    {
        var previous = (PlaybackDeferred, IsCursorResultExpired, ExpiredBannerText);
        UpdateExpirationCore(currentCursorSeconds, isPlaying);
        if (previous != (PlaybackDeferred, IsCursorResultExpired, ExpiredBannerText)) RaiseDispatchState();
    }

    private void UpdateExpirationCore(double currentCursorSeconds, bool isPlaying)
    {
        PlaybackDeferred = false;
        if (!SupportsWindowCursorControl || !HasComputedWindowRange || CanUnlinkTime)
        {
            IsCursorResultExpired = false;
            ExpiredBannerText = string.Empty;
            return;
        }
        var s = CompletedWindow!.StartSeconds;
        var e = CompletedWindow.EndSeconds;
        if (followCursor)
        {
            var deferred = isPlaying && NeedsCursorCatchUp(currentCursorSeconds);
            PlaybackDeferred = deferred;
            IsCursorResultExpired = deferred;
            ExpiredBannerText = deferred
                ? ReviewPanelCursorPolicy.FormatPlaybackDeferredBannerText(currentCursorSeconds, s, e)
                : string.Empty;
            return;
        }
        var shouldExpire = ReviewPanelCursorPolicy.IsCursorOutsideResultRange(currentCursorSeconds, s, e);
        IsCursorResultExpired = shouldExpire;
        ExpiredBannerText = shouldExpire
            ? ReviewPanelCursorPolicy.FormatExpiredBannerText(currentCursorSeconds, s, e)
            : string.Empty;
    }

    internal void RefreshLinkState(ReviewTargetLinkState? state)
    {
        if (state?.LastInputDigest != AppliedResultDigest) AppliedResultDigest = null;
        linkState = state;
        RaisePropertyChanged(nameof(TimeControl));
        RaisePropertyChanged(nameof(HasLinkBanner));
        RaisePropertyChanged(nameof(LinkBannerText));
        RaisePropertyChanged(nameof(CanUnlinkTime));
        RaisePropertyChanged(nameof(CanUnlinkBand));
        RaisePropertyChanged(nameof(CanUnlinkChannel));
        RaisePropertyChanged(nameof(IsTimeWindowEditable));
        RaisePropertyChanged(nameof(ExecutionMode));
        RaisePropertyChanged(nameof(InteractionClass));
        RaisePropertyChanged(nameof(IsFollowCursorEnabled));
        if (AlgorithmId == "rbp") RbpAnalysis.SetLinkedCursorDriven(IsLinkedCursorDriven);
        RaisePropertyChanged(nameof(DisplayFollowCursor));
        RaisePropertyChanged(nameof(FollowCursorToolTip));
        UpdateCursorExpiration(owner.PositionSeconds, owner.IsPlaying);
    }

    public bool CanMaximize => !IsBottomPreferred && !IsFloating;

    public bool IsFloating
    {
        get => isFloating;
        internal set
        {
            if (SetProperty(ref isFloating, value))
            {
                if (value && isMaximized) IsMaximized = false;
                RaisePropertyChanged(nameof(CanMaximize));
                RaisePropertyChanged(nameof(DockToolTip));
            }
        }
    }

    public bool IsMaximized
    {
        get => isMaximized;
        internal set
        {
            if (SetProperty(ref isMaximized, value))
                RaisePropertyChanged(nameof(MaximizeToolTip));
        }
    }

    public bool IsFocused
    {
        get => isFocused;
        internal set => SetProperty(ref isFocused, value);
    }

    public bool IsStale
    {
        get => isStale;
        internal set
        {
            if (SetProperty(ref isStale, value))
            {
                RaiseWindowStateChanged();
            }
        }
    }

    public double AnalysisPanelStartSeconds
    {
        get => startSeconds;
        internal set => SetProperty(ref startSeconds, value);
    }

    public string AnalysisPreparationText
    {
        get => preparationText;
        internal set => SetProperty(ref preparationText, value);
    }

    public string DockToolTip => IsFloating ? "停靠回主工作区" : "弹出为独立窗口";
    public string MaximizeToolTip => IsMaximized ? "还原为自动网格布局" : "放大独占右侧分析区";

    public WindowPreviewResponse? CurrentWindow => IsStale ? null : Binding?.CurrentWindow;
    public long TargetAnalysisCursorSample => Binding?.TargetCursorSample ?? -1;
    public long? DisplayedAnalysisCursorSample => IsStale ? null : Binding?.DisplayedCursorSample;
    public string AnalysisWindowState => IsStale ? "stale" : Binding?.DisplayedWindowStatus ?? "none";
    public bool IsAnalysisTargetDisplayed => !IsStale && Binding?.IsTargetDisplayed == true;
    public bool IsAnalysisLoading => Binding?.IsLoading ?? false;
    public string AnalysisStatusText => IsStale ? "参数已改变，等待自动分析。" : Binding?.StatusText ?? "未绑定分析结果。";
    public bool IsAnalysisAttached => Binding?.RunId is not null || Binding?.IsOnDemandAttached == true;

    // Shared panel view models & owner playback context
    public RbpReviewAnalysisViewModel RbpAnalysis => owner.RbpAnalysis;
    public PsdReviewAnalysisViewModel PsdAnalysis => owner.PsdAnalysis;
    public ReviewStftParameters StftParameters => owner.StftParameters;
    public StftReviewAnalysisViewModel StftAnalysis => owner.StftAnalysis;
    public ReviewSpectralValuesViewModel SpectralValues => owner.SpectralValues;
    public ReviewCustomFrequencyInspectionViewModel CustomFrequencyInspection => owner.CustomFrequencyInspection;
    public ConnectivityReviewAnalysisViewModel ConnectivityAnalysis => owner.ConnectivityAnalysis;
    public SleepStagingReviewAnalysisViewModel SleepStagingAnalysis => owner.SleepStagingAnalysis;
    public MicrostatesReviewAnalysisViewModel MicrostatesAnalysis => owner.MicrostatesAnalysis;
    public SpecparamReviewAnalysisViewModel SpecparamAnalysis => owner.SpecparamAnalysis;
    public EntropyReviewAnalysisViewModel EntropyAnalysis => owner.EntropyAnalysis;
    public PacReviewAnalysisViewModel PacAnalysis => owner.PacAnalysis;
    public DynamicConnectivityReviewViewModel DynamicConnectivityAnalysis => owner.DynamicConnectivityAnalysis;
    public EnvelopeCapReviewViewModel EnvelopeCapAnalysis => owner.EnvelopeCapAnalysis;
    public GaussianHmmReviewViewModel GaussianHmmAnalysis => owner.GaussianHmmAnalysis;
    public SourceLocalizationReviewViewModel SourceLocalizationAnalysis => owner.SourceLocalizationAnalysis;
    internal RecordingReviewViewModel Owner => owner;
    public BrainPlatform.Desktop.Shared.Time.RecordingTimeDisplayContext TimeDisplay => owner.TimeDisplay;
    public double PositionSeconds => owner.PositionSeconds;

    // Card-scoped scalar properties so multiple scalar panels stay completely independent
    public ReviewScalarParameters? ActiveScalarParameters => registration?.Configuration as ReviewScalarParameters;
    public ReviewScalarAnalysisViewModel? ActiveScalarAnalysis =>
        PanelKind == ReviewAnalysisPanelKind.Scalar ? registration?.Presentation as ReviewScalarAnalysisViewModel : null;

    public object? CorticalHaiAnalysis => PanelKind == ReviewAnalysisPanelKind.CorticalHai ? registration?.Presentation : null;
    public object? IndividualizedAnalysis => PanelKind == ReviewAnalysisPanelKind.Individualized ? registration?.Presentation : null;
    public bool HasSecondaryScalarChannel => AlgorithmId is "faa" or "brainbeat" or "brainbeat_individualized";

    internal void ApplyPresentation(WindowPreviewResponse? response)
    {
        ApplyExecutionSnapshotFromWindow(response);
        if (IsSpectralInspection) return;
        registration?.Apply(response, startSeconds);
    }

    internal void RaisePositionChanged() => RaisePropertyChanged(nameof(PositionSeconds));

    internal void RaiseWindowStateChanged()
    {
        RaiseDispatchState();
        RaisePropertyChanged(nameof(CurrentWindow));
        RaisePropertyChanged(nameof(TargetAnalysisCursorSample));
        RaisePropertyChanged(nameof(DisplayedAnalysisCursorSample));
        RaisePropertyChanged(nameof(AnalysisWindowState));
        RaisePropertyChanged(nameof(IsAnalysisTargetDisplayed));
        RaisePropertyChanged(nameof(IsAnalysisLoading));
        RaisePropertyChanged(nameof(AnalysisStatusText));
        RaisePropertyChanged(nameof(IsAnalysisAttached));
        RaisePropertyChanged(nameof(ExecutionMode));
        RaisePropertyChanged(nameof(InteractionClass));
    }
}
