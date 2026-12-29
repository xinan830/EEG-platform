using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record SpikeNet2StatusFilterOption(string Value, string Label);

public sealed partial class SpikeNet2ReviewViewModel
{
    private string rebuildMaxSuppressedText = "36";
    private int activeResultTabIndex;
    private IReadOnlyList<SpikeNet2WindowScoreRow> windowScoreRows = [];
    private SpikeNet2WindowScoreRow? selectedWindowScoreRow;
    private IReadOnlyList<SpikeNet2InputQualityRow> inputQualityRows = [];
    private int suppressedLeadCount;
    private string inputQualityScopeText = "暂无逐窗输入质量数据";

    private ICommand? setFullRangeCommand;
    private ICommand? seekSelectedCommand;
    private ICommand? selectCandidatesTabCommand;
    private ICommand? selectWindowScoresTabCommand;
    private ICommand? selectInputQualityTabCommand;
    private ICommand? switchToWindowScoresTabCommand;
    private ICommand? clearFocusedWindowQualityCommand;
    private SpikeNet2StatusFilterOption? selectedStatusFilterOption;

    public IReadOnlyList<SpikeNet2StatusFilterOption> StatusFilterOptions { get; } =
    [
        new("all", "全部状态"),
        new("pending", "待复核"),
        new("confirmed", "已确认"),
        new("excluded", "已排除"),
    ];

    public SpikeNet2StatusFilterOption SelectedStatusFilterOption
    {
        get => selectedStatusFilterOption ?? StatusFilterOptions[0];
        set
        {
            if (value is null || ReferenceEquals(selectedStatusFilterOption, value)) return;
            selectedStatusFilterOption = value;
            ReviewStatusFilter = value.Value;
            RaisePropertyChanged(nameof(SelectedStatusFilterOption));
            if (HasCompletedRun) _ = ApplyDisplayFilterAsync();
        }
    }

    public ICommand SetFullRangeCommand => setFullRangeCommand ??= new RelayCommand(() =>
    {
        if (TotalDurationSeconds <= 0) return;
        ScanStartSecondsText = "0";
        ScanEndSecondsText = TotalDurationSeconds.ToString("R", System.Globalization.CultureInfo.InvariantCulture);
    });

    public ICommand SeekSelectedCommand => seekSelectedCommand ??= new RelayCommand(() =>
    {
        if (SelectedCandidate is { } ev)
            SeekToTimeRequested?.Invoke(ev.RepresentativeTimeSeconds);
    });

    public ICommand SelectCandidatesTabCommand => selectCandidatesTabCommand ??= new RelayCommand(() => ActiveResultTabIndex = 0);
    public ICommand SelectWindowScoresTabCommand => selectWindowScoresTabCommand ??= new RelayCommand(() => ActiveResultTabIndex = 1);
    public ICommand SelectInputQualityTabCommand => selectInputQualityTabCommand ??= new RelayCommand(() => ActiveResultTabIndex = 2);

    public ICommand SwitchToWindowScoresTabCommand => switchToWindowScoresTabCommand ??= new RelayCommand(() =>
    {
        ActiveResultTabIndex = 1;
    });

    public ICommand ClearFocusedWindowQualityCommand => clearFocusedWindowQualityCommand ??= new RelayCommand(() =>
    {
        SelectedWindowScoreRow = null;
    });

    public void ViewCandidate(SpikeNet2CandidateEventDto item)
    {
        if (item is null) return;
        selectedCandidate = item;
        noteDraft = item.Note ?? string.Empty;
        RaisePropertyChanged(nameof(SelectedCandidate));
        RaisePropertyChanged(nameof(NoteDraft));
        RaisePropertyChanged(nameof(SelectedCandidateSummaryText));
        RaiseReviewCommands();
        SeekToTimeRequested?.Invoke(item.RepresentativeTimeSeconds);
    }

    public async Task ReviewCandidateAsync(SpikeNet2CandidateEventDto item, string status)
    {
        if (item is null) return;
        selectedCandidate = item;
        noteDraft = item.Note ?? string.Empty;
        RaisePropertyChanged(nameof(SelectedCandidate));
        RaisePropertyChanged(nameof(NoteDraft));
        RaisePropertyChanged(nameof(SelectedCandidateSummaryText));
        RaiseReviewCommands();
        await SaveReviewAsync(status);
    }

    public async Task SaveNoteForCandidateAsync(SpikeNet2CandidateEventDto item, string note)
    {
        if (item is null) return;
        selectedCandidate = item;
        noteDraft = note;
        RaisePropertyChanged(nameof(SelectedCandidate));
        RaisePropertyChanged(nameof(NoteDraft));
        RaisePropertyChanged(nameof(SelectedCandidateSummaryText));
        RaiseReviewCommands();
        await SaveReviewAsync(item.ReviewStatus);
    }

    public async Task WriteMarkerForCandidateAsync(SpikeNet2CandidateEventDto item)
    {
        if (item is null) return;
        selectedCandidate = item;
        RaisePropertyChanged(nameof(SelectedCandidate));
        RaiseReviewCommands();
        await WriteSelectedMarkerAsync();
    }

    public void OpenSourceForCandidate(SpikeNet2CandidateEventDto item)
    {
        if (item is null) return;
        selectedCandidate = item;
        RaisePropertyChanged(nameof(SelectedCandidate));
        RaiseReviewCommands();
        if (SourceCommand.CanExecute(null)) SourceCommand.Execute(null);
    }

    public int ActiveResultTabIndex
    {
        get => activeResultTabIndex;
        set
        {
            var clamped = Math.Clamp(value, 0, 2);
            if (!SetProperty(ref activeResultTabIndex, clamped)) return;
            RaisePropertyChanged(nameof(IsCandidatesTabActive));
            RaisePropertyChanged(nameof(IsWindowScoresTabActive));
            RaisePropertyChanged(nameof(IsInputQualityTabActive));
            RaisePropertyChanged(nameof(ShowCandidateFilterControls));
            RaisePropertyChanged(nameof(ActiveSectionTitleText));
        }
    }

    public bool IsCandidatesTabActive => ActiveResultTabIndex == 0;
    public bool IsWindowScoresTabActive => ActiveResultTabIndex == 1;
    public bool IsInputQualityTabActive => ActiveResultTabIndex == 2;
    public bool ShowCandidateFilterControls => IsCandidatesTabActive && HasCandidates;

    public IReadOnlyList<SpikeNet2WindowScoreRow> WindowScoreRows
    {
        get => windowScoreRows;
        private set => SetProperty(ref windowScoreRows, value);
    }

    public SpikeNet2WindowScoreRow? SelectedWindowScoreRow
    {
        get => selectedWindowScoreRow;
        set
        {
            if (!SetProperty(ref selectedWindowScoreRow, value)) return;
            RefreshInputQuality();
            if (value is not null)
                SeekToTimeRequested?.Invoke(value.CenterSeconds);
        }
    }

    public IReadOnlyList<SpikeNet2InputQualityRow> InputQualityRows
    {
        get => inputQualityRows;
        private set => SetProperty(ref inputQualityRows, value);
    }

    public int SuppressedLeadCount
    {
        get => suppressedLeadCount;
        private set
        {
            if (SetProperty(ref suppressedLeadCount, value))
                RaisePropertyChanged(nameof(InputQualityTabHeader));
        }
    }

    public string InputQualityScopeText
    {
        get => inputQualityScopeText;
        private set => SetProperty(ref inputQualityScopeText, value);
    }

    public bool IsQualityFocusedOnSingleWindow => SelectedWindowScoreRow is not null && WindowScores.Count > 1;

    // Compact status strip
    public bool IsModelReady => scanGrid?.Model.Available == true;
    public string ModelReadyShortText => scanGrid is null ? "检查中" : (IsModelReady ? "模型就绪" : "模型不可用");
    private bool AssumeSharedReference => scanGrid?.Issues.Any(i => i.Code == "SPIKENET2_CONFIRM_REFERENCE") == true;
    public string ChannelMappingShortText => scanGrid is { } g
        ? $"{g.MappedSourceChannels.Count}/19 导" + (AssumeSharedReference ? " · 假设共同参考" : "") : "—";
    public string FixedSfreqShortText => scanGrid is { FixedSfreqHz: > 0 } g ? $"{g.FixedSfreqHz} Hz" : "128 Hz";
    public string DurationShortText => TotalDurationSeconds <= 0
        ? "—"
        : TotalDurationSeconds < 60.0
            ? $"{TotalDurationSeconds:0.##} s"
            : FormatTime(TotalDurationSeconds);
    public string ScanActionButtonText => HasCompletedRun ? "重新扫描" : "开始扫描";

    // Unified workbench visibility (same compact layout for 1-window and multi-window recordings)
    public bool HasCompletedRun => CurrentRun?.Status == "completed";
    public int ValidWindowCount => CurrentRun is { } r
        ? r.ValidWindowCount
        : WindowScores.Count(w => w.IsValid && w.Score.HasValue);

    public bool IsIdleNoResult => !HasCompletedRun && !IsScanning;
    public bool IsAllWindowsInvalid => HasCompletedRun && ValidWindowCount == 0;
    public bool IsWorkbenchVisible => HasCompletedRun && ValidWindowCount > 0;
    public string ScanRangeLabel
    {
        get
        {
            var (start, end, error) = ReadScanRange();
            if (TotalDurationSeconds <= 0) return "等待录音信息";
            if (error.Length > 0) return "区间无效";
            var from = start ?? 0;
            var to = end ?? TotalDurationSeconds;
            return from == 0 && to == TotalDurationSeconds
                ? $"全段 · {to:0.######} 秒"
                : $"{from:0.######} – {to:0.######} 秒";
        }
    }
    public bool IsListFilteredEmpty => HasCandidates && FilteredCandidatesCount == 0;
    public string ResultIntervalText => WindowScores.Count == 0 ? "评分数据不可用"
        : $"评分区间   {WindowScores[0].StartSeconds:0.##} – {WindowScores[^1].EndSeconds:0.##} s";
    public bool HasCandidates => TotalCandidatesCount > 0;
    public bool HasNoCandidates => IsWorkbenchVisible && TotalCandidatesCount == 0;
    public bool HasExcludedReasons => !string.IsNullOrWhiteSpace(ExcludedReasonsText);
    public bool HasEligibilityIssues => EligibilityIssues.Count > 0;
    public bool HasSleepSummary => !string.IsNullOrWhiteSpace(SleepSummary);
    public bool HasLastActionMessage => !string.IsNullOrWhiteSpace(LastActionMessage);

    // Strictly separated threshold (candidate generation vs list display filter)
    public double GenerationThreshold => CurrentVersion?.GenerationThreshold ?? 0.50;
    public string GenerationThresholdLegendText => $"┄ 候选阈值 {GenerationThreshold:F2}";
    public string EmptyCandidatesSubtitleText => $"最高评分 {MaxWindowScoreText}，生成阈值 {GenerationThreshold:F2}";

    // Mockup-aligned clean labels
    private static bool IsFiltered(SpikeNet2RunResponse? run) =>
        run?.ContractVersion?.EndsWith("-bp0.5-70-notch50-v1", StringComparison.Ordinal) == true;
    public string ModelVersionChipText =>
        (scanGrid?.Model.ModelVersion is { Length: > 0 } v ? $"SpikeNet2 v{v}" : "SpikeNet2")
        + (IsFiltered(CurrentRun) ? " · 0.5–70 Hz + 50 Hz 陷波" : "");
    public string TrendChartTitleText => $"模型评分趋势 (阈值 {GenerationThreshold:F2})";
    public string CandidatesSectionTitleText => $"候选放电事件 (共 {TotalCandidatesCount} 个)";
    public string ActiveSectionTitleText => ActiveResultTabIndex switch
    {
        1 => $"逐窗评分 (共 {WindowScores.Count} 窗)",
        2 => InputQualityTabHeader,
        _ => CandidatesSectionTitleText,
    };
    public string TotalCandidatesDisplayText => $"{TotalCandidatesCount} 个";
    public string ConfirmedDisplayText => $"{ConfirmedCount} 个";
    public string MaxWindowScoreDisplayText
    {
        get
        {
            double? max = null;
            foreach (var w in WindowScores)
            {
                if (!w.IsValid || !w.Score.HasValue) continue;
                if (max is null || w.Score.Value > max.Value) max = w.Score.Value;
            }
            if (!max.HasValue) return "—";
            return max.Value < 0.01 ? $"{max.Value:F4}" : $"{max.Value:F2}";
        }
    }

    // Result tab headers
    public string CandidatesTabHeader => $"候选事件 ({TotalCandidatesCount})";
    public string WindowScoresTabHeader => $"逐窗评分 ({WindowScores.Count})";
    public string InputQualityTabHeader => SuppressedLeadCount > 0 ? $"输入质量 ({SuppressedLeadCount})" : "输入质量";
    public string ShortCandidatesTabLabel => "候选";
    public string ShortWindowScoresTabLabel => $"逐窗 ({WindowScores.Count})";
    public string ShortInputQualityTabLabel => SuppressedLeadCount > 0 ? $"质量 ({SuppressedLeadCount})" : "质量";

    // KPI & bottom footer
    public string MaxWindowScoreText
    {
        get
        {
            double? max = null;
            foreach (var w in WindowScores)
            {
                if (!w.IsValid || !w.Score.HasValue) continue;
                if (max is null || w.Score.Value > max.Value) max = w.Score.Value;
            }
            return max.HasValue ? $"{max.Value:F4}" : "—";
        }
    }

    public string CoveragePercentText
    {
        get
        {
            if (CurrentRun is not { } r) return "—";
            var total = r.ValidWindowCount + r.InvalidWindowCount;
            return total <= 0 ? "—" : $"{(100.0 * r.ValidWindowCount / total):0}%";
        }
    }

    public string BottomStatusText => CurrentRun is { Status: "completed" } r
        ? $"扫描完成 · 有效窗口 {r.ValidWindowCount}/{r.ValidWindowCount + r.InvalidWindowCount} · 有效时长 {r.ValidCoverageSeconds:0.0} s"
        : RunStatusText;

    public string CompactPageText =>
        $"{Page} / {Math.Max(1, (int)Math.Ceiling(FilteredCandidatesCount / (double)Math.Max(1, PageSize)))}";

    public bool ShowPagination => FilteredCandidatesCount > PageSize;

    private void RebuildWindowAndQualityPresentation()
    {
        WindowScoreRows = SpikeNet2QualityModels.BuildWindowScoreRows(WindowScores);
        selectedWindowScoreRow = null;
        RaisePropertyChanged(nameof(SelectedWindowScoreRow));
        RefreshInputQuality();
    }

    private void RefreshInputQuality()
    {
        var (rows, suppCount, scope) = SpikeNet2QualityModels.BuildInputQuality(
            WindowScores, SelectedWindowScoreRow?.SourceWindow);
        InputQualityRows = rows;
        SuppressedLeadCount = suppCount;
        InputQualityScopeText = scope;
        RaisePropertyChanged(nameof(IsQualityFocusedOnSingleWindow));
    }

    private void ApplyEligibility(SpikeNet2EligibilityResponse elig)
    {
        TotalDurationSeconds = elig.DurationSeconds;
        scanGrid = elig;
        UpdateScanRange();
        IsEligible = elig.IsEligible || (AssumeSharedReference && elig.Issues.Count == 1 && elig.Model.Available);
        RaiseActionStates();
        ModelBadgeText = elig.Model.Available ? $"模型就绪 ({elig.Model.ModelVersion})" : $"模型不可用 ({elig.Model.Code})";
        EligibilityIssues.Clear();
        foreach (var issue in elig.Issues.Where(i => i.Code != "SPIKENET2_CONFIRM_REFERENCE"))
            EligibilityIssues.Add($"{issue.Code}: {issue.Message}");
        if (!elig.Model.Available) EligibilityIssues.Add($"{elig.Model.Code}: {elig.Model.Message}");
        var status = !IsEligible ? "请查看下方阻断原因" : AssumeSharedReference ? "标签未注明参考，按共同参考假设处理" : "可扫描";
        EligibilityStatusText = $"时长 {elig.DurationSeconds:0.######} s · 原始 {elig.SourceSfreqHz:0.##} Hz · 已映射 {elig.MappedSourceChannels.Count} 导 · {status}";
        RaisePresentationStateChanged();
    }

    private void RaisePresentationStateChanged()
    {
        RaisePropertyChanged(nameof(IsModelReady));
        RaisePropertyChanged(nameof(ModelReadyShortText));
        RaisePropertyChanged(nameof(ChannelMappingShortText));
        RaisePropertyChanged(nameof(FixedSfreqShortText));
        RaisePropertyChanged(nameof(DurationShortText));
        RaisePropertyChanged(nameof(ScanActionButtonText));
        RaisePropertyChanged(nameof(HasCompletedRun));
        RaisePropertyChanged(nameof(ValidWindowCount));
        RaisePropertyChanged(nameof(IsIdleNoResult));
        RaisePropertyChanged(nameof(IsAllWindowsInvalid));
        RaisePropertyChanged(nameof(IsWorkbenchVisible));
        RaisePropertyChanged(nameof(IsListFilteredEmpty));
        RaisePropertyChanged(nameof(ResultIntervalText));
        RaisePropertyChanged(nameof(HasCandidates));
        RaisePropertyChanged(nameof(HasNoCandidates));
        RaisePropertyChanged(nameof(ShowCandidateFilterControls));
        RaisePropertyChanged(nameof(HasExcludedReasons));
        RaisePropertyChanged(nameof(HasEligibilityIssues));
        RaisePropertyChanged(nameof(HasSleepSummary));
        RaisePropertyChanged(nameof(HasLastActionMessage));
        RaisePropertyChanged(nameof(GenerationThreshold));
        RaisePropertyChanged(nameof(GenerationThresholdLegendText));
        RaisePropertyChanged(nameof(EmptyCandidatesSubtitleText));
        RaisePropertyChanged(nameof(ModelVersionChipText));
        RaisePropertyChanged(nameof(TrendChartTitleText));
        RaisePropertyChanged(nameof(CandidatesSectionTitleText));
        RaisePropertyChanged(nameof(ActiveSectionTitleText));
        RaisePropertyChanged(nameof(TotalCandidatesDisplayText));
        RaisePropertyChanged(nameof(ConfirmedDisplayText));
        RaisePropertyChanged(nameof(MaxWindowScoreDisplayText));
        RaisePropertyChanged(nameof(CandidatesTabHeader));
        RaisePropertyChanged(nameof(WindowScoresTabHeader));
        RaisePropertyChanged(nameof(InputQualityTabHeader));
        RaisePropertyChanged(nameof(ShortCandidatesTabLabel));
        RaisePropertyChanged(nameof(ShortWindowScoresTabLabel));
        RaisePropertyChanged(nameof(ShortInputQualityTabLabel));
        RaisePropertyChanged(nameof(MaxWindowScoreText));
        RaisePropertyChanged(nameof(CoveragePercentText));
        RaisePropertyChanged(nameof(BottomStatusText));
        RaisePropertyChanged(nameof(CompactPageText));
        RaisePropertyChanged(nameof(ShowPagination));
        RaiseOptionStateChanged();
    }
}
