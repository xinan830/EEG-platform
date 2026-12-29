using System.Collections.ObjectModel;
using System.Globalization;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

/// <summary>Independent offline SpikeNet2 IED screening, timeline, and human-review state.</summary>
public sealed partial class SpikeNet2ReviewViewModel : ObservableObject
{
    public const string PurposeDisclaimer = "离线科研筛查与复核（非临床诊断）";
    public string FixedConfigSummary => "固定输入：19导原始共享参考 → 18双极+19平均(37×128) · 128 Hz · 1 s窗 · 步长 0.25 s · 试验阈值未校准";

    private ISpikeNet2IedClient? client;
    private string? recordingId;
    private long generation;
    private CancellationTokenSource? pollCts;

    private bool isEligible;
    private string eligibilityStatusText = "未加载录音。";
    private string modelBadgeText = "模型待检";
    private string viewerContrastText = "当前阅图：未绑定 · 推理始终独立于显示参考/滤波/预处理/ICA";
    private string scanStartSecondsText = "";
    private string scanEndSecondsText = "";
    private SpikeNet2EligibilityResponse? scanGrid;
    private string rangeError = "";
    internal Func<Task>? RetryRegistrationAsync { get; set; }
    private SpikeNet2RunResponse? currentRun;
    private string runStatusText = "就绪（点击「开始扫描」执行；游标移动/播放不会触发扫描）";
    private double progressValue;
    private bool isScanning;
    private string errorMessage = "";
    private string coverageSummaryText = "—";
    private string excludedReasonsText = "";
    private double totalDurationSeconds;
    private IReadOnlyList<SpikeNet2WindowScoreDto> windowScores = [];
    private double cursorSeconds;

    private double displayMinScore;
    private string reviewStatusFilter = "all";
    private int page = 1;
    private int pageSize = 50;
    private int totalCandidatesCount;
    private int filteredCandidatesCount;
    private int confirmedCount;
    private int excludedCount;
    private string candidateDensityText = "—";
    private string confirmedDensityText = "—";
    private SpikeNet2CandidateVersionDto? currentVersion;
    private string rebuildThresholdText = "0.50";
    private string rebuildMergeGapText = "0.50";
    private bool bandpassNotch = true;
    private bool splitPeaks = true;
    public bool SplitPeaks { get => splitPeaks; set { if (SetProperty(ref splitPeaks, value)) RaiseOptionStateChanged(); } }
    public bool BandpassNotch
    {
        get => bandpassNotch;
        set { if (SetProperty(ref bandpassNotch, value)) { UpdateScanRange(); RaiseOptionStateChanged(); } }
    }
    private SpikeNet2CandidateEventDto? selectedCandidate;
    private string noteDraft = "";
    private bool includeFreeNotesInExport;
    private string lastActionMessage = "";

    public SpikeNet2ReviewViewModel()
    {
        SleepSummaryCommand = new AsyncRelayCommand(ShowSleepSummaryAsync, ReportActionError);
        SourceCommand = new AsyncRelayCommand(OpenSourceAsync, ReportActionError);
        StartScanCommand = new AsyncRelayCommand(StartScanAsync, ReportActionError);
        CancelScanCommand = new AsyncRelayCommand(CancelScanAsync, ReportActionError);
        ApplyFilterCommand = new AsyncRelayCommand(ApplyDisplayFilterAsync, ReportActionError);
        PreviousPageCommand = new AsyncRelayCommand(PreviousPageAsync, ReportActionError);
        NextPageCommand = new AsyncRelayCommand(NextPageAsync, ReportActionError);
        RebuildCandidatesCommand = new AsyncRelayCommand(RebuildCandidatesAsync, ReportActionError);
        ConfirmCandidateCommand = new AsyncRelayCommand(() => SaveReviewAsync("confirmed"), ReportActionError);
        ExcludeCandidateCommand = new AsyncRelayCommand(() => SaveReviewAsync("excluded"), ReportActionError);
        ResetCandidateCommand = new AsyncRelayCommand(() => SaveReviewAsync("pending"), ReportActionError);
        SaveNoteCommand = new AsyncRelayCommand(() => SaveReviewAsync(SelectedCandidate?.ReviewStatus ?? "pending"), ReportActionError);
        WriteMarkerCommand = new AsyncRelayCommand(WriteSelectedMarkerAsync, ReportActionError);
        RefreshCommand = new AsyncRelayCommand(RefreshCurrentStateAsync, ReportActionError);
    }

    internal void ReportActionError(Exception ex) => ErrorMessage = ex.Message;

    public Action<double>? SeekToTimeRequested { get; set; }
    public TimeSpan PollInterval { get; set; } = TimeSpan.FromMilliseconds(250);

    public ObservableCollection<string> EligibilityIssues { get; } = [];
    public ObservableCollection<SpikeNet2CandidateEventDto> Candidates { get; } = [];

    public ICommand StartScanCommand { get; }
    public ICommand CancelScanCommand { get; }
    public ICommand ApplyFilterCommand { get; }
    public ICommand PreviousPageCommand { get; }
    public ICommand NextPageCommand { get; }
    public ICommand RebuildCandidatesCommand { get; }
    public ICommand ConfirmCandidateCommand { get; }
    public ICommand ExcludeCandidateCommand { get; }
    public ICommand ResetCandidateCommand { get; }
    public ICommand SaveNoteCommand { get; }
    public ICommand WriteMarkerCommand { get; }
    public ICommand RefreshCommand { get; }

    public bool IsEligible { get => isEligible; private set { if (SetProperty(ref isEligible, value)) RaiseActionStates(); } }
    public string EligibilityStatusText { get => eligibilityStatusText; private set => SetProperty(ref eligibilityStatusText, value); }
    public string ModelBadgeText { get => modelBadgeText; private set => SetProperty(ref modelBadgeText, value); }
    public string ViewerContrastText { get => viewerContrastText; private set => SetProperty(ref viewerContrastText, value); }
    public string ScanStartSecondsText
    {
        get => scanStartSecondsText;
        set { if (SetProperty(ref scanStartSecondsText, value)) UpdateScanRange(); }
    }
    public string ScanEndSecondsText
    {
        get => scanEndSecondsText;
        set { if (SetProperty(ref scanEndSecondsText, value)) UpdateScanRange(); }
    }

    private void UpdateScanRange()
    {
        RaisePropertyChanged(nameof(ScanRangeLabel));
        rangeError = ReadScanRange().Error;
        RaisePropertyChanged(nameof(ErrorMessage));
        RaisePropertyChanged(nameof(HasError));
        RaisePropertyChanged(nameof(CanRequestScan));
        RaisePropertyChanged(nameof(CanStartScan));
    }

    private (double? Start, double? End, string Error) ReadScanRange()
    {
        static double? Parse(string text) => string.IsNullOrWhiteSpace(text) ? null :
            double.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out var value) ? value : double.NaN;

        var start = Parse(ScanStartSecondsText);
        var end = Parse(ScanEndSecondsText);
        var from = start ?? 0;
        var to = end ?? TotalDurationSeconds;
        if (!double.IsFinite(from) || !double.IsFinite(to) || from < 0 || to < 0)
            return (null, null, "起点和终点请填写非负秒数，或留空。");
        if (scanGrid is not { } grid) return (start, end, "");
        if (BandpassNotch && grid.SourceSfreqHz <= 140)
            return (null, null, "专用滤波要求原始采样率高于 140 Hz，请取消勾选。");
        if (from >= to)
            return (null, null, $"起点须早于终点，录音范围为 0–{TotalDurationSeconds:0.######} 秒。");
        if (to > TotalDurationSeconds)
            return (null, null, $"终点超出录音时长 {TotalDurationSeconds:0.######} 秒。");
        if (grid.FixedSfreqHz > 0 && grid.DefaultStepSamples > 0)
        {
            // The backend anchors complete windows at recording time zero.
            var step = (double)grid.DefaultStepSamples / grid.FixedSfreqHz;
            var width = (double)grid.FixedWindowSamples / grid.FixedSfreqHz;
            if (Math.Ceiling(from / step) * step + width > to)
                return (null, null, $"区间须包含完整的 {width:0.###} 秒窗口，窗起点每 {step:0.###} 秒一个。");
        }
        return (start, end, "");
    }
    public Action<AnalysisExecutionSnapshotDto?>? SnapshotChanged { get; set; }
    public SpikeNet2RunResponse? CurrentRun { get => currentRun; private set { if (SetProperty(ref currentRun, value)) { RaiseActionStates(); RaisePresentationStateChanged(); SnapshotChanged?.Invoke(value?.ExecutionSnapshot); } } }
    public string RunStatusText { get => runStatusText; private set => SetProperty(ref runStatusText, value); }
    public double ProgressValue { get => progressValue; private set => SetProperty(ref progressValue, value); }
    public bool IsScanning { get => isScanning; private set { if (SetProperty(ref isScanning, value)) { RaiseActionStates(); RaisePresentationStateChanged(); } } }
    public bool CanStartScan => CanRequestScan;
    public bool CanRequestScan => rangeError.Length == 0 && !IsScanning && IsEligible && client is not null && !string.IsNullOrWhiteSpace(recordingId);
    public bool CanCancelScan => IsScanning && CurrentRun is not null;
    public string ErrorMessage
    {
        get => rangeError.Length == 0 ? errorMessage : rangeError;
        private set { if (SetProperty(ref errorMessage, value)) RaisePropertyChanged(nameof(HasError)); }
    }
    public bool HasError => !string.IsNullOrWhiteSpace(ErrorMessage);
    public string CoverageSummaryText { get => coverageSummaryText; private set => SetProperty(ref coverageSummaryText, value); }
    public string ExcludedReasonsText { get => excludedReasonsText; private set => SetProperty(ref excludedReasonsText, value); }
    public double TotalDurationSeconds { get => totalDurationSeconds; private set { if (SetProperty(ref totalDurationSeconds, value)) RaisePresentationStateChanged(); } }
    public IReadOnlyList<SpikeNet2WindowScoreDto> WindowScores { get => windowScores; private set { if (SetProperty(ref windowScores, value)) { RebuildWindowAndQualityPresentation(); RaiseActionStates(); RaisePresentationStateChanged(); } } }
    public double CursorSeconds { get => cursorSeconds; private set => SetProperty(ref cursorSeconds, value); }

    public double DisplayMinScore { get => displayMinScore; set => SetProperty(ref displayMinScore, Math.Clamp(value, 0.0, 1.0)); }
    public string ReviewStatusFilter { get => reviewStatusFilter; set => SetProperty(ref reviewStatusFilter, value); }
    public int Page { get => page; private set { if (SetProperty(ref page, value)) RaisePagination(); } }
    public int PageSize { get => pageSize; set { if (SetProperty(ref pageSize, Math.Clamp(value, 1, 500))) RaisePagination(); } }
    public int TotalCandidatesCount { get => totalCandidatesCount; private set { if (SetProperty(ref totalCandidatesCount, value)) RaisePresentationStateChanged(); } }
    public int FilteredCandidatesCount { get => filteredCandidatesCount; private set { if (SetProperty(ref filteredCandidatesCount, value)) { RaisePagination(); RaisePresentationStateChanged(); } } }
    public int ConfirmedCount { get => confirmedCount; private set => SetProperty(ref confirmedCount, value); }
    public int ExcludedCount { get => excludedCount; private set => SetProperty(ref excludedCount, value); }
    public string CandidateDensityText { get => candidateDensityText; private set => SetProperty(ref candidateDensityText, value); }
    public string ConfirmedDensityText { get => confirmedDensityText; private set => SetProperty(ref confirmedDensityText, value); }
    public string PageSummaryText => $"第 {Page} 页 · 筛选 {FilteredCandidatesCount} / 总计 {TotalCandidatesCount}";
    public SpikeNet2CandidateVersionDto? CurrentVersion { get => currentVersion; private set { SetProperty(ref currentVersion, value); RaisePropertyChanged(nameof(CanExport)); ResetSleepSummary(); RaisePresentationStateChanged(); RaiseOptionStateChanged(); } }
    public string RebuildThresholdText { get => rebuildThresholdText; set { if (SetProperty(ref rebuildThresholdText, value)) RaiseOptionStateChanged(); } }
    public string RebuildMergeGapText { get => rebuildMergeGapText; set { if (SetProperty(ref rebuildMergeGapText, value)) RaiseOptionStateChanged(); } }
    public bool IncludeFreeNotesInExport { get => includeFreeNotesInExport; set => SetProperty(ref includeFreeNotesInExport, value); }
    public string LastActionMessage { get => lastActionMessage; private set { if (SetProperty(ref lastActionMessage, value)) RaisePresentationStateChanged(); } }

    public SpikeNet2CandidateEventDto? SelectedCandidate
    {
        get => selectedCandidate;
        set
        {
            if (!SetProperty(ref selectedCandidate, value)) return;
            NoteDraft = value?.Note ?? string.Empty;
            RaisePropertyChanged(nameof(SelectedCandidateSummaryText));
            RaiseReviewCommands();
            if (value is not null)
                SeekToTimeRequested?.Invoke(value.RepresentativeTimeSeconds);
        }
    }

    public string SelectedCandidateSummaryText => SelectedCandidate is not { } ev
        ? "选择候选事件可定位原始波形并进行人工复核。"
        : $"区间 {FormatTimeMs(ev.SpanStartSeconds)}–{FormatTimeMs(ev.SpanEndSeconds)} · 代表时刻（最高分窗中心，非真实波峰）{FormatTimeMs(ev.RepresentativeTimeSeconds)} · 分数 {ev.PeakScore:F3} · {ev.WindowCount} 窗 · {TranslateStatus(ev.ReviewStatus)} (rev {ev.ReviewRevision})";

    public string NoteDraft { get => noteDraft; set => SetProperty(ref noteDraft, value); }

    /// <summary>Updates ONLY the visual cursor indicator; never triggers API calls or scanning.</summary>
    public void SetCursorSeconds(double seconds)
    {
        if (double.IsFinite(seconds) && seconds >= 0.0)
            CursorSeconds = seconds;
    }

    public void UpdateViewerContrast(string montageLabel, string filterLabel, bool preprocessingEnabled)
    {
        var prep = preprocessingEnabled ? "预处理开" : "预处理关";
        ViewerContrastText = $"当前阅图：{montageLabel} · {filterLabel} · {prep}（不影响 SpikeNet2 固定输入与分数）";
    }

    public ICommand SleepSummaryCommand { get; }
    public ICommand SourceCommand { get; }
    internal Func<SleepStagingResponse?>? SleepResult { get; set; }
    internal event Action<double, double>? SourceRequested;
    private string sleepSummary = "";
    public string SleepSummary { get => sleepSummary; private set { if (SetProperty(ref sleepSummary, value)) RaisePropertyChanged(nameof(HasSleepSummary)); } }
    private CancellationTokenSource? sleepQuery;

    internal void ResetSleepSummary()
    {
        sleepQuery?.Cancel();
        sleepQuery = null;
        SleepSummary = "";
    }

    private async Task ShowSleepSummaryAsync()
    {
        ResetSleepSummary();
        if (client is null || CurrentVersion is not { } version) return;
        var sleep = SleepResult?.Invoke();
        if (sleep is null || sleep.RecordingId != recordingId || string.IsNullOrEmpty(sleep.StagingDigest))
        {
            SleepSummary = "请先打开同一录音的睡眠分期并完成分期。";
            return;
        }
        using var query = new CancellationTokenSource();
        sleepQuery = query;
        SleepSummary = "正在按有效覆盖计算各期密度…";
        try
        {
            var request = new IedSleepRequest(sleep.RecordingId, sleep.StagingDigest,
                sleep.Epochs.Select(ep => new IedSleepEpoch(ep.StartSeconds, ep.EndSeconds, ep.Stage)).ToArray());
            var rows = await client.GetSleepDistributionAsync(version.RunId, version.VersionId, request, query.Token);
            if (query.IsCancellationRequested) return;
            SleepSummary = $"分期 {request.Digest[..Math.Min(10, request.Digest.Length)]} · 全部候选 / 已确认 · 每有效分钟\n" +
                string.Join("\n", rows.Select(row =>
                    $"{(row.Stage == "unknown" ? "未分期" : row.Stage)}    {row.Coverage:F2} s    {row.Candidates} / {row.Confirmed} 个    " +
                    (row.Coverage > 0 ? $"{row.CandidateRate:F2} / {row.ConfirmedRate:F2} 次/分" : "无有效覆盖")));
        }
        catch (Exception ex)
        {
            if (!query.IsCancellationRequested) SleepSummary = $"分期关联不可用：{ex.Message}";
        }
        finally { if (sleepQuery == query) sleepQuery = null; }
    }

    private Task OpenSourceAsync()
    {
        if (SelectedCandidate is not { } item) return Task.CompletedTask;
        var width = Math.Min(TotalDurationSeconds, Math.Max(10, item.SpanEndSeconds - item.SpanStartSeconds));
        var start = Math.Clamp((item.SpanStartSeconds + item.SpanEndSeconds - width) / 2,
                               0, Math.Max(0, TotalDurationSeconds - width));
        if (width < 4 || SourceRequested is null)
            LastActionMessage = "录音不足 4 秒或当前未启用联动。";
        else SourceRequested(start, start + width);
        return Task.CompletedTask;
    }

    private long pageRequest;

    private void ResetCandidateFilters()
    {
        DisplayMinScore = 0;
        selectedStatusFilterOption = StatusFilterOptions[0];
        ReviewStatusFilter = selectedStatusFilterOption.Value;
        RaisePropertyChanged(nameof(SelectedStatusFilterOption));
        Page = 1;
    }

    private void ResetRunData()
    {
        ResetCandidateFilters();
        Candidates.Clear();
        WindowScores = [];
        ActiveResultTabIndex = 0;
        CurrentRun = null;
        CurrentVersion = null;
        SelectedCandidate = null;
        IsScanning = false;
        ProgressValue = 0.0;
        TotalCandidatesCount = FilteredCandidatesCount = ConfirmedCount = ExcludedCount = 0;
        CoverageSummaryText = CandidateDensityText = ConfirmedDensityText = "—";
        ExcludedReasonsText = "";
    }

    public void Clear(string statusMessage = "AI 癫痫样放电检测面板已关闭。")
    {
        Interlocked.Increment(ref generation);
        StopPolling();
        client = null;
        recordingId = null;
        ResetDraftOptionsForRecordingSwitch();
        TotalDurationSeconds = 0;
        scanGrid = null;
        UpdateScanRange();
        IsEligible = false;
        EligibilityIssues.Clear();
        ResetRunData();
        ErrorMessage = "";
        LastActionMessage = "";
        RunStatusText = statusMessage;
        EligibilityStatusText = statusMessage;
        ModelBadgeText = "未连接";
    }

    private void RaiseActionStates()
    {
        RaisePropertyChanged(nameof(CanRequestScan));
        RaisePropertyChanged(nameof(CanStartScan));
        RaisePropertyChanged(nameof(CanCancelScan));
        RaisePropertyChanged(nameof(CanRebuildCandidates));
        RaisePropertyChanged(nameof(CanExport));
    }

    public bool CanRebuildCandidates => CurrentRun?.Status == "completed" && WindowScores.Count > 0;

    [System.Diagnostics.CodeAnalysis.MemberNotNullWhen(true, nameof(client), nameof(recordingId), nameof(CurrentRun), nameof(CurrentVersion))]
    public bool CanExport => client is not null && !string.IsNullOrWhiteSpace(recordingId)
        && CurrentRun is { Status: "completed" } run && run.RecordingId == recordingId
        && CurrentVersion is { } version && version.RunId == run.RunId && !string.IsNullOrWhiteSpace(version.VersionId);
    public bool HasSelectedCandidate => SelectedCandidate is not null;
    public bool CanGoPreviousPage => Page > 1;
    public bool CanGoNextPage => Page * PageSize < FilteredCandidatesCount;

    private void RaiseReviewCommands()
    {
        RaisePropertyChanged(nameof(HasSelectedCandidate));
    }

    private void RaisePagination()
    {
        RaisePropertyChanged(nameof(PageSummaryText));
        RaisePropertyChanged(nameof(CompactPageText));
        RaisePropertyChanged(nameof(ShowPagination));
        RaisePropertyChanged(nameof(CanGoPreviousPage));
        RaisePropertyChanged(nameof(CanGoNextPage));
    }

    private void StopPolling()
    {
        var old = Interlocked.Exchange(ref pollCts, null);
        if (old is null) return;
        old.Cancel();
        old.Dispose();
    }

    public static string FormatTime(double seconds) => FormatTimeMs(seconds).Split('.')[0];
    public static string FormatTimeMs(double seconds) {
        var time = TimeSpan.FromSeconds(Math.Max(0, seconds));
        return $"{(long)time.TotalHours:00}:{time:mm\\:ss\\.ff}";
    }

    public static string TranslateStatus(string status) => status switch
    {
        "confirmed" => "已确认",
        "excluded" => "已排除",
        _ => "待审",
    };
}
