using System.Collections.ObjectModel;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Waveform;
using BrainPlatform.Desktop.Modules.Recordings.Access;
using BrainPlatform.Desktop.Modules.Montages.Domain;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel : ObservableObject, IAsyncDisposable
{
    private readonly RecordingReviewSession session;
    private readonly WorkspaceMontageSelection<MontageProfile> montageSelection;
    private readonly IRecordingAccessSession reviewReader;
    private readonly RecordingMontageCatalogResult catalog;
    private readonly RecordingPlaybackTimeCoordinator playback;
    private readonly bool ownsPlayback;
    private readonly int samplingRateHz;
    private readonly int sourceChannelCount;
    private readonly string projectName;
    private readonly string recordingName;
    private readonly DateTimeOffset recordingStartUtc;
    private readonly RecordingEventStore? eventStore;
    private readonly string recordingId;
    private readonly OperationNotificationCenter? notifications;
    private readonly IReadOnlyDictionary<string, ReviewAnalysisCoordinator> analysisCoordinators;
    private readonly IReadOnlyDictionary<string, ReviewAlgorithmPanelRegistration> analysisPanels;
    private readonly IAlgorithmClient? analysisAlgorithmClient;
    private readonly LatestDelayedTask filterUpdater = new();
    private double highPassHz = 1;
    private double lowPassHz = 30;
    private double notchHz = 50;
    private readonly WaveformDisplaySettings displaySettings = new();
    private Task? viewportDurationUpdateTask;
    private bool viewportDurationUpdatePending;
    private double viewportStartSeconds;
    private RecordingReviewFrame? publishedFrame;
    private double publishedVisibleDuration;
    private readonly string? analysisRecordingDirectory;
    private RegisteredRecording? analysisRecording;
    private readonly CancellationTokenSource analysisLifetime = new();
    public ReviewRbpParameters RbpParameters { get; } = new();
    public RbpReviewAnalysisViewModel RbpAnalysis { get; } = new();
    public ReviewStftParameters StftParameters { get; } = new();
    public StftReviewAnalysisViewModel StftAnalysis { get; } = new();
    public ReviewScalarParameters FaaParameters { get; } = new("faa", "F3", "F4", "f4_channel",
        new Dictionary<string, object?> { ["low_hz"] = 1d, ["high_hz"] = 50d, ["notch_hz"] = 50d });
    public ReviewScalarParameters IapfParameters { get; } = new("iapf");
    public ReviewScalarParameters ThetaBetaParameters { get; } = new("theta_beta");
    public ReviewScalarParameters BrainbeatParameters { get; } = new("brainbeat", "Fz", "Pz", "secondary_channel");
    public ReviewScalarAnalysisViewModel FaaAnalysis { get; } = new("无量纲", ReviewScalarProjectors.Faa, "faa");
    public ReviewScalarAnalysisViewModel IapfAnalysis { get; } = new("Hz", ReviewScalarProjectors.Iapf, "iapf");
    public ReviewScalarAnalysisViewModel ThetaBetaAnalysis { get; } = new("无量纲", ReviewScalarProjectors.ThetaBeta, "theta_beta");
    public ReviewScalarAnalysisViewModel BrainbeatAnalysis { get; } = new("ratio", ReviewScalarProjectors.Brainbeat, "brainbeat");

    public RecordingReviewViewModel(
        IRecordingAccessSession reader,
        RecordingMontageCatalogResult catalog,
        double visibleDurationSeconds = 10,
        string? recordingName = null,
        string? projectName = null,
        IRecordingReviewFilter? filter = null,
        Func<double>? playbackClockSeconds = null,
        string? recordingDirectory = null,
        EventDefinitionService? eventDefinitionService = null,
        OperationNotificationCenter? notifications = null,
        IReadOnlyList<ReviewAnalysisCoordinator>? analysisCoordinators = null,
        RecordingTimeDisplaySettings? timeDisplaySettings = null,
        RecordingPlaybackTimeCoordinator? playbackCoordinator = null,
        IAlgorithmClient? algorithmClient = null,
        BrainPlatform.Desktop.Modules.Review.Export.IRecordingSignalExportClient? signalExportClient = null,
        RegisteredRecording? registeredAnalysisRecording = null)
    {
        ArgumentNullException.ThrowIfNull(reader);
        ArgumentNullException.ThrowIfNull(catalog);
        reviewReader = reader;
        this.catalog = catalog;
        recordingId = reader.Manifest.SessionId.ToString("N");
        montageSelection = new WorkspaceMontageSelection<MontageProfile>(recordingId, catalog.AcquisitionMontage,
            catalog.CompatibleViewingMontages.Select(item => item.Profile));
        session = new RecordingReviewSession(reader, catalog, montageSelection, visibleDurationSeconds, filter);
        samplingRateHz = reader.Manifest.SamplingRateHz;
        var durationSamples = checked((long)Math.Round(
            reader.DurationSeconds * samplingRateHz, MidpointRounding.AwayFromZero));
        playback = playbackCoordinator ?? new RecordingPlaybackTimeCoordinator(
            recordingId, samplingRateHz, durationSamples, playbackClockSeconds);
        ownsPlayback = playbackCoordinator is null;
        if (!string.Equals(playback.RecordingId, recordingId, StringComparison.Ordinal) ||
            playback.SamplingRateHz != samplingRateHz || playback.DurationSamples != durationSamples)
        {
            throw new ArgumentException("播放协调器与当前录音身份或采样范围不一致。", nameof(playbackCoordinator));
        }
        recordingStartUtc = reader.Manifest.RecordingStartUtc;
        InitializeTimeDisplay(timeDisplaySettings ?? new RecordingTimeDisplaySettings());
        sourceChannelCount = reader.Manifest.Channels.Count(channel =>
            channel.Kind is AcquisitionChannelKind.Reference or AcquisitionChannelKind.Bipolar);
        this.projectName = string.IsNullOrWhiteSpace(projectName)
            ? reader.Manifest.Project.Name
            : projectName;
        this.recordingName = string.IsNullOrWhiteSpace(recordingName)
            ? "采集记录"
            : recordingName;
        eventStore = recordingDirectory is null ? null : new RecordingEventStore(recordingDirectory);
        EventDefinitionService = eventDefinitionService;
        this.notifications = notifications;
        analysisAlgorithmClient = algorithmClient;
        IapfAnalysis.ConfigureFitClient(algorithmClient);
        analysisPanels = ReviewAlgorithmPanels.Create(this, montageSelection);
        this.analysisCoordinators = analysisCoordinators is not null
            ? analysisCoordinators.ToDictionary(item => item.AlgorithmId, StringComparer.Ordinal)
            : algorithmClient is null ? new Dictionary<string, ReviewAnalysisCoordinator>()
            : analysisPanels.Values.ToDictionary(item => item.AlgorithmId,
                item => item.CreateCoordinator(algorithmClient), StringComparer.Ordinal);
        analysisRecordingDirectory = recordingDirectory;
        analysisRecording = registeredAnalysisRecording;
        InitializeImportedInput();
        this.signalExportClient = signalExportClient ?? algorithmClient as BrainPlatform.Desktop.Modules.Review.Export.IRecordingSignalExportClient;
        InitializeEventCommands();
        OpenRbpAnalysisCommand = new AsyncRelayCommand(() => OpenAnalysisAsync("rbp"), ReportCommandError);
        OpenStftAnalysisCommand = new AsyncRelayCommand(() => OpenAnalysisAsync("stft"), ReportCommandError);
        InitializePsdAnalysis();
        InitializeSpectralValues();
        InitializeCustomFrequencyInspection();
        InitializeConnectivityAnalysis();
        InitializeSleepStagingAnalysis();
        InitializeSpikeNet2Analysis();
        InitializeMicrostatesAnalysis();
        InitializeSpecparamAnalysis();
        InitializeEntropyAnalysis();
        InitializePacAnalysis();
        InitializeDynamicConnectivityAnalysis();
        InitializeEnvelopeCapAnalysis();
        InitializeGaussianHmmAnalysis();
        InitializeSourceLocalizationAnalysis();
        InitializePreprocessing(algorithmClient);
        OpenFaaAnalysisCommand = new AsyncRelayCommand(() => OpenAnalysisAsync("faa"), ReportCommandError);
        OpenIapfAnalysisCommand = new AsyncRelayCommand(() => OpenAnalysisAsync("iapf"), ReportCommandError);
        OpenCorticalHaiAnalysisCommand = new AsyncRelayCommand(() => OpenAnalysisAsync("cortical_hai"), ReportCommandError);
        OpenMeditationAnalysisCommand = new AsyncRelayCommand(() => OpenAnalysisAsync("meditation_feedback"), ReportCommandError);
        OpenFatigueAnalysisCommand = new AsyncRelayCommand(() => OpenAnalysisAsync("fatigue_index"), ReportCommandError);
        OpenThetaBetaAnalysisCommand = new AsyncRelayCommand(() => OpenAnalysisAsync("theta_beta"), ReportCommandError);
        OpenBrainbeatAnalysisCommand = new AsyncRelayCommand(() => OpenAnalysisAsync("brainbeat"), ReportCommandError);
        OpenIndividualizedBrainbeatAnalysisCommand = new AsyncRelayCommand(() => OpenAnalysisAsync("brainbeat_individualized"), ReportCommandError);
        CloseAnalysisCommand = new AsyncRelayCommand(CloseAnalysisAsync, ReportCommandError);
        foreach (var parameters in analysisPanels.Values.Select(item => item.Configuration).Distinct())
            parameters.PropertyChanged += OnAnalysisConfigurationChanged;
        RbpAnalysis.PropertyChanged += OnRbpTopomapPropertyChanged;
        displaySettings.PropertyChanged += OnDisplaySettingsChanged;
        session.Changed += OnSessionChanged;
    }

    public IReadOnlyList<MontageProfile> CompatibleViewingMontages => temporaryWaveformMontage is { } temporary
        ? [.. montageSelection.AvailableMontages, temporary] : montageSelection.AvailableMontages;

    internal WorkspaceMontageSelection<MontageProfile> WorkspaceMontageSelection => montageSelection;

    public bool HasCompatibleViewingMontages => !HasImportedInputs && CompatibleViewingMontages.Count > 0;

    public string MontageSelectionHint => HasCompatibleViewingMontages
        ? "默认使用采集时导联快照；仅可切换同一通道配置且映射兼容的导联，不修改原始记录。"
        : catalog.Incompatible.FirstOrDefault()?.Reason ?? "当前记录没有可用的兼容导联，显示原始通道。";

    public System.Windows.Input.ICommand OpenRbpAnalysisCommand { get; }

    public System.Windows.Input.ICommand OpenStftAnalysisCommand { get; }

    public System.Windows.Input.ICommand OpenFaaAnalysisCommand { get; }
    public System.Windows.Input.ICommand OpenIapfAnalysisCommand { get; }
    public System.Windows.Input.ICommand OpenThetaBetaAnalysisCommand { get; }
    public System.Windows.Input.ICommand OpenBrainbeatAnalysisCommand { get; }
    public System.Windows.Input.ICommand OpenIndividualizedBrainbeatAnalysisCommand { get; }

    public System.Windows.Input.ICommand CloseAnalysisCommand { get; }

    public bool IsAnalysisPanelOpen => OpenAnalysisSlots.Count > 0;
    public ReviewAlgorithmPanelRegistration? ActiveAnalysisPanel => ActiveAnalysisSlot?.Registration;
    public ReviewAnalysisPanelKind? ActiveAnalysisPanelKind => ActiveAnalysisSlot?.PanelKind;
    public bool IsRbpAnalysisPanelOpen => ActiveAnalysisPanelKind == ReviewAnalysisPanelKind.Rbp;
    public bool IsPsdAnalysisPanelOpen => ActiveAnalysisPanelKind == ReviewAnalysisPanelKind.Psd;
    public bool IsStftAnalysisPanelOpen => ActiveAnalysisPanel?.PanelKind == ReviewAnalysisPanelKind.Stft;
    public bool IsFaaAnalysisPanelOpen => ActiveAnalysisPanel?.AlgorithmId == "faa";
    public bool IsIapfAnalysisPanelOpen => ActiveAnalysisPanel?.AlgorithmId == "iapf";
    public bool IsThetaBetaAnalysisPanelOpen => ActiveAnalysisPanel?.AlgorithmId == "theta_beta";
    public bool IsBrainbeatAnalysisPanelOpen => ActiveAnalysisPanel?.AlgorithmId is "brainbeat" or "brainbeat_individualized";
    public ReviewScalarParameters? ActiveScalarParameters => ActiveAnalysisSlot?.ActiveScalarParameters;
    public ReviewScalarAnalysisViewModel? ActiveScalarAnalysis => ActiveAnalysisSlot?.ActiveScalarAnalysis;
    public bool HasSecondaryScalarChannel => ActiveAnalysisSlot?.HasSecondaryScalarChannel == true;
    public string AnalysisPanelTitle => ActiveAnalysisSlot?.DisplayName ?? "算法分析";

    public string AnalysisPreparationText
    {
        get => ActiveAnalysisSlot?.AnalysisPreparationText ?? fallbackAnalysisPreparationText;
        private set
        {
            if (ActiveAnalysisSlot is { } slot) slot.AnalysisPreparationText = value;
            else fallbackAnalysisPreparationText = value;
            RaisePropertyChanged(nameof(AnalysisPreparationText));
        }
    }

    public bool CanEditSelectedEvent => SelectedRecordingEvent is { Source: EventSource.ManualButton or EventSource.KeyboardShortcut };

    public WaveformDisplaySettings DisplaySettings => displaySettings;

    public string AcquisitionMontageText => catalog.AcquisitionMontageStatusText;

    public MontageProfile? AcquisitionMontage => session.AcquisitionMontage;

    public MontageProfile? CurrentViewingMontage => session.SelectedViewingMontage;

    public RecordingReviewFrame? CurrentFrame => session.CurrentFrame;

    internal Task<ReviewDisplayFrame?> TryBuildDisplayFrameAsync(
        RecordingReviewFrame frame,
        int plotWidthPixels,
        CancellationToken cancellationToken) =>
        session.TryBuildDisplayFrameAsync(frame, ViewportStartSeconds,
            VisibleDurationSeconds, plotWidthPixels, cancellationToken);

    public double PositionSeconds => playback.PositionSeconds;

    public double AnalysisPanelStartSeconds => ActiveAnalysisSlot?.AnalysisPanelStartSeconds ?? fallbackAnalysisPanelStartSeconds;

    public Guid ReviewSessionId => session.ReviewSessionId;

    /// <summary>The left edge shown by the chart. This changes at render cadence while navigating.</summary>
    public double ViewportStartSeconds => viewportStartSeconds;

    public double DurationSeconds => session.DurationSeconds;

    public int SamplingRateHz => samplingRateHz;
    public string RecordingId => recordingId;

    public int SourceChannelCount => sourceChannelCount;

    public string ProjectName => projectName;

    public string RecordingName => recordingName;

    public DateTimeOffset RecordingStartUtc => recordingStartUtc;
    public long RecordingFirstSampleCounter => reviewReader.FirstSampleCounter;

    public double VisibleDurationSeconds => session.VisibleDurationSeconds;

    public int OutputChannelCount => session.CurrentFrame?.OutputChannelNames.Count ?? 0;

    public bool IsLoading => session.IsLoading;

    public bool IsPlaying => playback.IsPlaying;

    public bool IsCompleted => playback.IsCompleted;

    public string PlaybackSpeedText => $"{playback.PlaybackRate:0.0#}X";

    public string StatusText => session.StatusText;

    public WindowPreviewResponse? CurrentAnalysisWindow => ActiveAnalysisSlot?.CurrentWindow;

    /// <summary>Requested cursor and displayed backend window are intentionally separate.</summary>
    public long TargetAnalysisCursorSample => ActiveAnalysisSlot?.TargetAnalysisCursorSample ?? -1;

    public long? DisplayedAnalysisCursorSample => ActiveAnalysisSlot?.DisplayedAnalysisCursorSample;

    public string AnalysisWindowState => ActiveAnalysisSlot?.AnalysisWindowState ?? "none";

    public bool IsAnalysisTargetDisplayed => ActiveAnalysisSlot?.IsAnalysisTargetDisplayed == true;

    public bool IsAnalysisLoading => ActiveAnalysisSlot?.IsAnalysisLoading == true;

    public string AnalysisStatusText => ActiveAnalysisSlot?.AnalysisStatusText ?? "未绑定分析结果。";

    public bool IsAnalysisAttached => ActiveAnalysisSlot?.IsAnalysisAttached == true;

    public ReviewPreparationState PreparationState => session.PreparationState;

    public double? PreparationProgress => PreparationState.Progress;

    public double HighPassHz
    {
        get => highPassHz;
        set
        {
            if (SetProperty(ref highPassHz, value))
            {
                ScheduleFilterUpdate();
            }
        }
    }

    public double LowPassHz
    {
        get => lowPassHz;
        set
        {
            if (SetProperty(ref lowPassHz, value))
            {
                ScheduleFilterUpdate();
            }
        }
    }

    public double NotchHz
    {
        get => notchHz;
        set
        {
            if (SetProperty(ref notchHz, value))
            {
                ScheduleFilterUpdate();
            }
        }
    }

    public double SensitivityMicrovoltsPerMillimeter
    {
        get => displaySettings.SensitivityMicrovoltsPerMillimeter;
        set => displaySettings.SensitivityMicrovoltsPerMillimeter = value;
    }

    public double PaperSpeedMillimetersPerSecond
    {
        get => displaySettings.PaperSpeedMillimetersPerSecond;
        set => displaySettings.PaperSpeedMillimetersPerSecond = value;
    }

    public HorizontalTimeScaleMode HorizontalTimeScaleMode
    {
        get => displaySettings.HorizontalTimeScaleMode;
        set => displaySettings.HorizontalTimeScaleMode = value;
    }

    public bool IsPaperSpeedMode
    {
        get => displaySettings.IsPaperSpeedMode;
        set
        {
            if (value)
            {
                HorizontalTimeScaleMode = HorizontalTimeScaleMode.PaperSpeed;
            }
        }
    }

    public bool IsTimebaseMode
    {
        get => displaySettings.IsTimebaseMode;
        set
        {
            if (value)
            {
                HorizontalTimeScaleMode = HorizontalTimeScaleMode.Timebase;
            }
        }
    }

    public double TimebaseSecondsPerScreen
    {
        get => displaySettings.TimebaseSecondsPerScreen;
        set => displaySettings.TimebaseSecondsPerScreen = value;
    }

    public double EffectiveTimebaseSeconds => VisibleDurationSeconds;

    public double DerivedPaperSpeedMillimetersPerSecond => displaySettings.ViewportWidthDips <= 0
        ? 0
        : displaySettings.DerivedPaperSpeedMillimetersPerSecond;

    public async Task InitializeAsync()
    {
        await session.InitializeAsync();
        if (isDisposing) return;
        await LoadEventsAsync();
        if (isDisposing) return;
        await LoadEnabledDefinitionsAsync();
        if (isDisposing) return;
        UpdateViewportStart(session.ViewportStartSeconds);
    }



    public Task SetVisibleDurationAsync(double visibleDurationSeconds) =>
        session.SetVisibleDurationAsync(visibleDurationSeconds, playback.PositionSeconds);

    public void UpdateViewportWidth(double widthDips)
    {
        if (!double.IsFinite(widthDips) || widthDips <= 0 || Math.Abs(widthDips - displaySettings.ViewportWidthDips) < 0.5)
        {
            return;
        }

        displaySettings.ViewportWidthDips = widthDips;
    }

    public void UpdateScreenScale(ScreenScaleContext value)
    {
        displaySettings.ScreenScale = value;
    }

    public async Task SelectViewingMontageAsync(MontageProfile? montage)
    {
        if (temporaryWaveformMontage is not null && ReferenceEquals(montage, temporaryWaveformMontage))
        {
            await session.SetTemporaryMontageProfileAsync(montage);
            RaisePropertyChanged(nameof(CurrentViewingMontage));
            return;
        }
        var previous = montageSelection.Capture();
        var changed = montageSelection.Select(montage);
        if (!changed && session.TemporaryMontageProfile is null) return;
        var selected = montageSelection.Capture();
        if (changed)
        {
            if (analysisRecording is { } registered)
                UpdateAlgorithmMontageInputs(registered, previous, selected);
            InvalidateSlots(OpenAnalysisSlots.Where(slot => !slot.IsSpikeNet2Ied).ToArray());
            SyncSpikeNet2ViewerContrast();
        }
        if (session.TemporaryMontageProfile is not null)
            await session.SetTemporaryMontageProfileAsync(null);
        else await session.RefreshMontageSelectionAsync(playback.PositionSeconds);
        RaisePropertyChanged(nameof(CurrentViewingMontage));
    }

    public void ReportMontageSelectionError(Exception exception) => ReportCommandError(exception);

    public async ValueTask DisposeAsync()
    {
        if (isDisposing) return;
        isDisposing = true;
        CancelEventPlacement();
        ResetAllAnalysisLinks();
        playback.Pause();
        analysisLifetime.Cancel();
        foreach (var openSlot in OpenAnalysisSlots.ToArray()) openSlot.PreparationCancellation?.Cancel();
        analysisUpdater.Dispose();
        IapfAnalysis.Dispose();
        DisposePreprocessing();
        CustomFrequencyInspection.PropertyChanged -= OnCustomFrequencyInspectionChanged;
        ConnectivityAnalysis.PropertyChanged -= OnConnectivityAnalysisPropertyChanged;
        SleepStagingAnalysis.PropertyChanged -= OnSleepStagingAnalysisPropertyChanged;
        MicrostatesAnalysis.PropertyChanged -= OnMicrostatesAnalysisPropertyChanged;
        SpecparamAnalysis.PropertyChanged -= OnSpecparamAnalysisPropertyChanged;
        foreach (var parameters in analysisPanels.Values.Select(item => item.Configuration).Distinct())
            parameters.PropertyChanged -= OnAnalysisConfigurationChanged;
        TimeDisplay.PropertyChanged -= OnTimeDisplayChanged;
        viewportLoader.Dispose();
        filterUpdater.Dispose();
        displaySettings.PropertyChanged -= OnDisplaySettingsChanged;
        session.Changed -= OnSessionChanged;
        await DetachAnalysisAsync();
        await session.DisposeAsync();
        temporaryWaveformMontage = null;
        if (ownsPlayback) playback.Dispose();
    }

    private void OnSessionChanged(object? sender, EventArgs e)
    {
        Preprocessing.SetDisplayMontageCompatible(session.TemporaryMontageProfile is null &&
            session.CurrentFrame?.HasTemporaryMontage != true);
        RaisePropertyChanged(nameof(AcquisitionMontageText));
        RaisePropertyChanged(nameof(CurrentViewingMontage));
        if (!ReferenceEquals(publishedFrame, session.CurrentFrame))
        {
            // A drag preview keeps the previous chart viewport until the
            // replacement frame is complete. Commit the viewport immediately
            // before publishing that frame so SciChart never renders a new
            // axis against an old/partial frame.
            if (pendingPreviewViewportStart is { } pending &&
                session.CurrentFrame is not null &&
                Math.Abs(session.ViewportStartSeconds - pending) < 0.000_001)
            {
                pendingPreviewViewportStart = null;
                UpdateViewportStart(pending);
            }
            publishedFrame = session.CurrentFrame;
            RaisePropertyChanged(nameof(CurrentFrame));
        }
        RaisePropertyChanged(nameof(WindowTimeText));
        if (Math.Abs(publishedVisibleDuration - session.VisibleDurationSeconds) > 0.000_001)
        {
            publishedVisibleDuration = session.VisibleDurationSeconds;
            UpdateViewportStart(GetFollowViewportStart(playback.PositionSeconds));
            RaisePropertyChanged(nameof(VisibleDurationSeconds));
        }
        RaisePropertyChanged(nameof(OutputChannelCount));
        RaisePropertyChanged(nameof(IsLoading));
        RaisePropertyChanged(nameof(StatusText));
        RaisePropertyChanged(nameof(PreparationState));
        RaisePropertyChanged(nameof(PreparationProgress));
        NotifyOpenSlotsPositionChanged();
    }


    private void PublishPlaybackChanges(bool wasPlaying, bool wasCompleted)
    {
        Preprocessing.SetPlaybackActive(IsPlaying);
        if (wasPlaying != IsPlaying) RaisePropertyChanged(nameof(IsPlaying));
        if (wasCompleted != IsCompleted) RaisePropertyChanged(nameof(IsCompleted));
        NotifyOpenSlotsPositionChanged();
    }

    private void ScheduleFilterUpdate()
    {
        filterUpdater.Schedule(TimeSpan.FromMilliseconds(220), async cancellationToken =>
        {
            try
            {
                cancellationToken.ThrowIfCancellationRequested();
                await session.SetFilterAsync(new RecordingReviewFilterSettings(
                    HighPassHz, LowPassHz, NotchHz <= 0 ? null : NotchHz), playback.PositionSeconds);
            }
            catch (ArgumentException)
            {
                // A transient invalid pair can occur while two selectors update.
            }
        });
    }


    private void OnDisplaySettingsChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        RaisePropertyChanged(e.PropertyName);
        RaiseHorizontalScalePropertiesChanged();
        if (e.PropertyName is nameof(WaveformDisplaySettings.PaperSpeedMillimetersPerSecond)
            or nameof(WaveformDisplaySettings.HorizontalTimeScaleMode)
            or nameof(WaveformDisplaySettings.TimebaseSecondsPerScreen)
            or nameof(WaveformDisplaySettings.ViewportWidthDips)
            or nameof(WaveformDisplaySettings.ScreenScale))
        {
            ScheduleViewportDurationUpdate();
        }
    }

    private void RaiseHorizontalScalePropertiesChanged()
    {
        RaisePropertyChanged(nameof(IsPaperSpeedMode));
        RaisePropertyChanged(nameof(IsTimebaseMode));
        RaisePropertyChanged(nameof(EffectiveTimebaseSeconds));
        RaisePropertyChanged(nameof(DerivedPaperSpeedMillimetersPerSecond));
    }
}
