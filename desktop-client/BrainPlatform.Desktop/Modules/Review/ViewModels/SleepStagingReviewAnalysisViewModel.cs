using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Shared.Time;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record SleepStagingChannelOption(string Id, string Label);

public sealed record SleepStageBarSegment(string Label, double Fraction, Brush Brush, string ToolTipText);

public sealed record SleepStageProbabilityRow(string Stage, string Label, double Probability, string PercentageText, Brush BarBrush);

public sealed record SleepStageSummaryCard(string Stage, string Label, string DurationText, string PercentageText, Brush AccentBrush);

public sealed partial class SleepStagingReviewAnalysisViewModel : ObservableObject
{
    public const string AutoOptionId = "__auto__";
    public const string NoneOptionId = "none";

    private static readonly (string Stage, string Label, Color Color)[] StageMeta =
    {
        ("W", "清醒 W", Color.FromRgb(245, 158, 11)),
        ("R", "REM R", Color.FromRgb(239, 68, 68)),
        ("N1", "浅睡 N1", Color.FromRgb(56, 189, 248)),
        ("N2", "中睡 N2", Color.FromRgb(37, 99, 235)),
        ("N3", "深睡 N3", Color.FromRgb(67, 56, 202)),
    };

    private static readonly Brush DefaultBadgeBrush = FreezeBrush(Color.FromRgb(100, 116, 139));
    private SleepStagingChannelOption[] eegOptions = Array.Empty<SleepStagingChannelOption>();
    private SleepStagingChannelOption[] eogOptions = new[]
    {
        new SleepStagingChannelOption(AutoOptionId, "自动"),
        new SleepStagingChannelOption(NoneOptionId, "不使用"),
    };
    private SleepStagingChannelOption[] emgOptions = new[]
    {
        new SleepStagingChannelOption(AutoOptionId, "自动"),
        new SleepStagingChannelOption(NoneOptionId, "不使用"),
    };

    private string? selectedEegChannel;
    private string selectedEogSourceKey = AutoOptionId;
    private string selectedEmgSourceKey = AutoOptionId;
    private bool isChannelSettingsOpen;
    private bool isDetailsExpanded;
    private SleepStagingResponse? currentResponse;
    private SleepMicrostructureResponse? currentMicrostructure;
    private int microstructureRevision;
    private double cursorSeconds;
    private SleepStagingEpochDto? currentEpoch;
    private string statusText = "打开面板后将自动执行睡眠分期…";
    private bool isLoading;
    private bool hasResult;
    private string modalityBadgeText = "待检测模态";
    private string shortModalityBadgeText = "待检测";
    private string warningsText = string.Empty;
    private string provenanceSummaryText = string.Empty;
    private string activeChannelsBriefText = string.Empty;
    private string modelProvenanceDetailText = string.Empty;
    private string microstructureStatusText = "睡眠分期完成后可检测 N2/N3 纺锤波与慢波。";
    private string currentEpochHeaderText = "当前 epoch: --";
    private string currentEpochTimeText = "--";
    private string currentEpochBadgeText = "--";
    private string currentEpochProbInlineText = string.Empty;
    private Brush currentEpochStageBrush = DefaultBadgeBrush;
    private SleepStageProbabilityRow[] currentProbabilities = Array.Empty<SleepStageProbabilityRow>();
    private SleepStageBarSegment[] currentProbabilitySegments = Array.Empty<SleepStageBarSegment>();
    private SleepStageSummaryCard[] stageSummaryCards = Array.Empty<SleepStageSummaryCard>();
    private SleepStageBarSegment[] stageCompositionSegments = Array.Empty<SleepStageBarSegment>();

    public IReadOnlyList<SleepStagingChannelOption> EegOptions => eegOptions;
    public IReadOnlyList<SleepStagingChannelOption> EogOptions => eogOptions;
    public IReadOnlyList<SleepStagingChannelOption> EmgOptions => emgOptions;

    public string? SelectedEegChannel { get => selectedEegChannel; set => SetProperty(ref selectedEegChannel, value); }
    public string SelectedEogSourceKey { get => selectedEogSourceKey; set => SetProperty(ref selectedEogSourceKey, value); }
    public string SelectedEmgSourceKey { get => selectedEmgSourceKey; set => SetProperty(ref selectedEmgSourceKey, value); }
    public bool IsChannelSettingsOpen { get => isChannelSettingsOpen; set => SetProperty(ref isChannelSettingsOpen, value); }
    public bool IsDetailsExpanded { get => isDetailsExpanded; set => SetProperty(ref isDetailsExpanded, value); }

    public IReadOnlyList<SleepStagingEpochDto> Epochs => currentResponse?.Epochs ?? Array.Empty<SleepStagingEpochDto>();
    public SleepStagingStatisticsDto? Statistics => currentResponse?.Statistics;
    public SleepStagingProvenanceDto? Provenance => currentResponse?.Provenance;
    public SleepMicrostructureResponse? Microstructure => currentMicrostructure;
    public IReadOnlyList<SleepMicrostructureEventDto> MicrostructureEvents =>
        currentMicrostructure?.Events ?? Array.Empty<SleepMicrostructureEventDto>();
    public string MicrostructureStatusText => microstructureStatusText;
    public IReadOnlyList<SleepMicrostructureSummaryDto> MicrostructureSummaries =>
        currentMicrostructure?.Summaries ?? Array.Empty<SleepMicrostructureSummaryDto>();
    public SleepStagingResponse? Result => currentResponse;
    public string? StagingDigest => currentResponse?.StagingDigest;
    public int MicrostructureRevision => Volatile.Read(ref microstructureRevision);

    public void ApplyMicrostructure(SleepMicrostructureResponse response)
    {
        currentMicrostructure = response;
        microstructureStatusText = $"纺锤波 {response.Events.Count(e => e.Kind == "spindle")} 个 · 慢波 {response.Events.Count(e => e.Kind == "slow_wave")} 个";
        if (response.Isolated) microstructureStatusText += " · 已隔离拒收段，边界保护 5 秒，忽略不足 30 秒的连续片段";
        RaisePropertyChanged(nameof(Microstructure));
        RaisePropertyChanged(nameof(MicrostructureEvents));
        RaisePropertyChanged(nameof(MicrostructureSummaries));
        RaisePropertyChanged(nameof(MicrostructureStatusText));
        OnMicrostructureChanged();
    }
    public void SetMicrostructureStatus(string value)
    {
        microstructureStatusText = value;
        RaisePropertyChanged(nameof(MicrostructureStatusText));
    }
    public void ClearMicrostructure(string message = "坏段配置已变化，请重新检测睡眠微结构。")
    {
        Interlocked.Increment(ref microstructureRevision);
        currentMicrostructure = null;
        microstructureStatusText = message;
        RaisePropertyChanged(nameof(Microstructure));
        RaisePropertyChanged(nameof(MicrostructureEvents));
        RaisePropertyChanged(nameof(MicrostructureSummaries));
        RaisePropertyChanged(nameof(MicrostructureStatusText));
        OnMicrostructureChanged();
    }

    public double CursorSeconds => cursorSeconds;
    public SleepStagingEpochDto? CurrentEpoch => currentEpoch;
    public string StatusText { get => statusText; internal set => SetProperty(ref statusText, value); }
    public bool IsLoading { get => isLoading; private set => SetProperty(ref isLoading, value); }
    public bool HasResult { get => hasResult; private set => SetProperty(ref hasResult, value); }
    public string ModalityBadgeText { get => modalityBadgeText; private set => SetProperty(ref modalityBadgeText, value); }
    public string ShortModalityBadgeText { get => shortModalityBadgeText; private set => SetProperty(ref shortModalityBadgeText, value); }
    public string WarningsText { get => warningsText; private set => SetProperty(ref warningsText, value); }
    public string ProvenanceSummaryText { get => provenanceSummaryText; private set => SetProperty(ref provenanceSummaryText, value); }
    public string ActiveChannelsBriefText { get => activeChannelsBriefText; private set => SetProperty(ref activeChannelsBriefText, value); }
    public string ModelProvenanceDetailText { get => modelProvenanceDetailText; private set => SetProperty(ref modelProvenanceDetailText, value); }
    public string CurrentEpochHeaderText { get => currentEpochHeaderText; private set => SetProperty(ref currentEpochHeaderText, value); }
    public string CurrentEpochTimeText { get => currentEpochTimeText; private set => SetProperty(ref currentEpochTimeText, value); }
    public string CurrentEpochBadgeText { get => currentEpochBadgeText; private set => SetProperty(ref currentEpochBadgeText, value); }
    public string CurrentEpochProbInlineText { get => currentEpochProbInlineText; private set => SetProperty(ref currentEpochProbInlineText, value); }
    public Brush CurrentEpochStageBrush { get => currentEpochStageBrush; private set => SetProperty(ref currentEpochStageBrush, value); }
    public IReadOnlyList<SleepStageProbabilityRow> CurrentProbabilities => currentProbabilities;
    public IReadOnlyList<SleepStageBarSegment> CurrentProbabilitySegments => currentProbabilitySegments;
    public IReadOnlyList<SleepStageSummaryCard> StageSummaryCards => stageSummaryCards;
    public IReadOnlyList<SleepStageBarSegment> StageCompositionSegments => stageCompositionSegments;

    public string TibText => Statistics is { } s ? $"{s.TibMinutes:F1} min" : "--";
    public string TstText => Statistics is { } s ? $"{s.TstMinutes:F1} min" : "--";
    public string SptText => Statistics?.SptMinutes is double v ? $"{v:F1} min" : "不可用";
    public string WasoText => Statistics?.WasoMinutes is double v ? $"{v:F1} min" : "不可用";
    public string SeText => Statistics is { } s ? $"{s.SleepEfficiencyPct:F1}%" : "--";
    public string SmeText => Statistics?.SleepMaintenanceEfficiencyPct is double v ? $"{v:F1}%" : "不可用";
    public string SolText => Statistics?.SleepOnsetLatencyMinutes is double v ? $"{v:F1} min" : "不可用";
    public string RemLatText => Statistics?.RemLatencyMinutes is double v ? $"{v:F1} min" : "不可用";

    public void ApplyOptions(SleepStagingOptionsResponse options)
    {
        ArgumentNullException.ThrowIfNull(options);
        eegOptions = options.EegChannels.Select(c => new SleepStagingChannelOption(c.Name, c.Name)).ToArray();

        var recEog = options.EogChannels.FirstOrDefault(c => c.SourceKey == options.RecommendedEogSourceKey)?.Name;
        var eogList = new List<SleepStagingChannelOption>
        {
            new(AutoOptionId, recEog is not null ? $"自动 ({recEog})" : "自动 (无)"),
        };
        foreach (var ch in options.EogChannels)
            eogList.Add(new SleepStagingChannelOption(ch.SourceKey, ch.IsEogProxy ? $"{ch.Name} (代理)" : ch.Name));
        eogList.Add(new SleepStagingChannelOption(NoneOptionId, "不使用"));
        eogOptions = eogList.ToArray();

        var recEmg = options.EmgChannels.FirstOrDefault(c => c.SourceKey == options.RecommendedEmgSourceKey)?.Name;
        var emgList = new List<SleepStagingChannelOption>
        {
            new(AutoOptionId, recEmg is not null ? $"自动 ({recEmg})" : "无下颌EMG"),
        };
        foreach (var ch in options.EmgChannels)
            emgList.Add(new SleepStagingChannelOption(ch.SourceKey, ch.Name));
        emgList.Add(new SleepStagingChannelOption(NoneOptionId, "不使用"));
        emgOptions = emgList.ToArray();

        RaisePropertyChanged(nameof(EegOptions));
        RaisePropertyChanged(nameof(EogOptions));
        RaisePropertyChanged(nameof(EmgOptions));

        if (string.IsNullOrEmpty(selectedEegChannel) || eegOptions.All(o => o.Id != selectedEegChannel))
            SelectedEegChannel = options.RecommendedEegChannel ?? eegOptions.FirstOrDefault()?.Id;
        if (eogOptions.All(o => o.Id != selectedEogSourceKey))
            SelectedEogSourceKey = AutoOptionId;
        if (emgOptions.All(o => o.Id != selectedEmgSourceKey))
            SelectedEmgSourceKey = AutoOptionId;
    }

    public void ApplyResponse(SleepStagingResponse response, double positionSeconds, RecordingTimeDisplayContext? timeDisplay = null)
    {
        Interlocked.Increment(ref microstructureRevision);
        ArgumentNullException.ThrowIfNull(response);
        ClearMicrostructure("请按当前分期检测微结构。");
        currentResponse = response;
        IsLoading = false;
        HasResult = true;
        StatusText = string.Empty;

        var prov = response.Provenance;
        ModalityBadgeText = FormatModalityMode(prov.ModalityMode);
        ShortModalityBadgeText = FormatShortModalityMode(prov.ModalityMode);
        WarningsText = string.Join(" ", prov.Warnings);
        var tailNote = prov.TrailingUnscoredSeconds >= 0.5 ? $" · 尾部未评分 {prov.TrailingUnscoredSeconds:F1}s" : string.Empty;
        ActiveChannelsBriefText =
            $"EEG {prov.EegChannel}" +
            (prov.EogChannel is not null ? $" · EOG {prov.EogChannel}" : string.Empty) +
            (prov.EmgChannel is not null ? $" · EMG {prov.EmgChannel}" : string.Empty) +
            $" · {prov.EpochCount} epochs";
        ModelProvenanceDetailText = $"引擎: {prov.EngineName} {prov.EngineVersion} · 模型: {prov.ClassifierModelId}{tailNote} · {prov.PreprocessingNote}";

        if (prov.MedianStd is { } std)
            ModelProvenanceDetailText += "\n30 秒窗标准差中位数 · " + string.Join(" · ", std.Select(x => $"{x.Key} {x.Value:F2} µV"));
        if (prov.Calibration is { Length: > 0 } ranges)
            ModelProvenanceDetailText += "\n导入量程 · " + string.Join(" · ", ranges);
        ActiveChannelsBriefText += response.Review is { } review
            ? $" · 统计 #{review.FirstEpoch + 1}–#{review.EndExclusive} · 人工修改 {review.Corrections.Count} 期"
            : " · 统计全段已评分窗口";
        ProvenanceSummaryText = ActiveChannelsBriefText + tailNote;
        var tib = Math.Max(0.001, response.Statistics.TibMinutes);
        stageSummaryCards = StageMeta.Select(meta =>
        {
            var dur = response.Statistics.StageDurationsMinutes.TryGetValue(meta.Stage, out var d) ? d : 0d;
            var pct = response.Statistics.StagePercentages.TryGetValue(meta.Stage, out var p) ? p : 0d;
            var denom = meta.Stage == "W" ? "总时长" : "总睡眠";
            if (meta.Stage != "W" && response.Statistics.TstMinutes == 0)
                return new SleepStageSummaryCard(meta.Stage, meta.Label, "0 min", "无睡眠", FreezeBrush(meta.Color));
            return new SleepStageSummaryCard(meta.Stage, meta.Label, $"{dur:F1} min", $"{pct:F1}% {denom}", FreezeBrush(meta.Color));
        }).ToArray();
        stageCompositionSegments = StageMeta.Select(meta =>
        {
            var dur = response.Statistics.StageDurationsMinutes.TryGetValue(meta.Stage, out var d) ? d : 0d;
            var sharePct = (dur / tib) * 100.0;
            return new SleepStageBarSegment(meta.Stage, dur / tib, FreezeBrush(meta.Color), $"{meta.Label}: {dur:F1} min (占总时长 {sharePct:F1}%)");
        }).ToArray();

        RaisePropertyChanged(nameof(Epochs));
        RaisePropertyChanged(nameof(Statistics));
        RaisePropertyChanged(nameof(Provenance));
        RaisePropertyChanged(nameof(StageSummaryCards));
        RaisePropertyChanged(nameof(StageCompositionSegments));
        RaiseStatPropertiesChanged();
        OnReviewRangeChanged();
        SetCursorSeconds(positionSeconds, timeDisplay);
    }

    public void SetCursorSeconds(double seconds, RecordingTimeDisplayContext? timeDisplay = null)
    {
        cursorSeconds = Math.Max(0d, seconds);
        RaisePropertyChanged(nameof(CursorSeconds));

        if (currentResponse is null || currentResponse.Epochs.Count == 0)
        {
            currentEpoch = null;
            CurrentEpochHeaderText = "当前 epoch: --";
            CurrentEpochTimeText = "--";
            CurrentEpochBadgeText = "--";
            CurrentEpochProbInlineText = string.Empty;
            CurrentEpochStageBrush = DefaultBadgeBrush;
            currentProbabilities = Array.Empty<SleepStageProbabilityRow>();
            currentProbabilitySegments = Array.Empty<SleepStageBarSegment>();
            RaiseEpochProbProperties();
            return;
        }

        var matched = currentResponse.Epochs.FirstOrDefault(e => seconds >= e.StartSeconds && seconds < e.EndSeconds);
        currentEpoch = matched;
        RaisePropertyChanged(nameof(CurrentEpoch));

        if (matched is null)
        {
            CurrentEpochHeaderText = "当前游标位于末尾未评分段（不足 30s）";
            CurrentEpochTimeText = $"{FormatClock(seconds)}（末尾未评分）";
            CurrentEpochBadgeText = "未评分";
            CurrentEpochProbInlineText = string.Empty;
            CurrentEpochStageBrush = DefaultBadgeBrush;
            currentProbabilities = Array.Empty<SleepStageProbabilityRow>();
            currentProbabilitySegments = Array.Empty<SleepStageBarSegment>();
            RaiseEpochProbProperties();
            return;
        }

        var axisRange = $"{FormatClock(matched.StartSeconds)} – {FormatClock(matched.EndSeconds)}";
        CurrentEpochTimeText = $"#{matched.EpochIndex + 1} · {axisRange}";
        CurrentEpochBadgeText = $"判期 {matched.Stage} · {matched.Confidence * 100.0:F0}%";
        CurrentEpochHeaderText = $"Epoch #{matched.EpochIndex + 1} ({axisRange}) · 判期 {matched.Stage} · 置信度 {matched.Confidence * 100.0:F0}%";
        if (matched.OriginalStage is { } original)
        {
            CurrentEpochBadgeText = $"人工 {matched.Stage} · AI {original}";
            CurrentEpochHeaderText = $"{axisRange} · {CurrentEpochBadgeText}";
        }
        if (matched.QualityFlags is { Length: > 0 } notes) CurrentEpochTimeText += " · " + string.Join(" ", notes);
        if (matched.Probabilities.Values.Max() < 0.6) CurrentEpochBadgeText += " · 建议复核";
        var matchedMeta = StageMeta.FirstOrDefault(m => m.Stage == matched.Stage);
        CurrentEpochStageBrush = matchedMeta.Stage is not null ? FreezeBrush(matchedMeta.Color) : DefaultBadgeBrush;

        currentProbabilities = StageMeta.Select(meta =>
        {
            var prob = matched.Probabilities.TryGetValue(meta.Stage, out var p) ? p : 0d;
            return new SleepStageProbabilityRow(meta.Stage, meta.Label, prob, $"{prob * 100.0:F0}%", FreezeBrush(meta.Color));
        }).ToArray();
        currentProbabilitySegments = currentProbabilities.Select(row =>
            new SleepStageBarSegment(row.Stage, row.Probability, row.BarBrush, $"{row.Label}: {row.PercentageText}")).ToArray();
        CurrentEpochProbInlineText = string.Join("   ", currentProbabilities.Select(r => $"{r.Stage} {r.PercentageText}"));
        RaiseEpochProbProperties();
    }

    public void Clear(string message, bool isLoading = false)
    {
        currentResponse = null;
        currentMicrostructure = null;
        microstructureStatusText = "睡眠分期完成后可检测 N2/N3 纺锤波与慢波。";
        currentEpoch = null;
        IsLoading = isLoading;
        HasResult = false;
        StatusText = message;
        ModalityBadgeText = string.Empty;
        ShortModalityBadgeText = isLoading ? "分析中" : "未就绪";
        WarningsText = string.Empty;
        ProvenanceSummaryText = string.Empty;
        ActiveChannelsBriefText = string.Empty;
        ModelProvenanceDetailText = string.Empty;
        CurrentEpochHeaderText = "当前 epoch: --";
        CurrentEpochTimeText = "--";
        CurrentEpochBadgeText = "--";
        CurrentEpochProbInlineText = string.Empty;
        CurrentEpochStageBrush = DefaultBadgeBrush;
        currentProbabilities = Array.Empty<SleepStageProbabilityRow>();
        currentProbabilitySegments = Array.Empty<SleepStageBarSegment>();
        stageSummaryCards = Array.Empty<SleepStageSummaryCard>();
        stageCompositionSegments = Array.Empty<SleepStageBarSegment>();
        RaisePropertyChanged(nameof(Epochs));
        RaisePropertyChanged(nameof(Statistics));
        RaisePropertyChanged(nameof(Provenance));
        RaisePropertyChanged(nameof(Microstructure));
        RaisePropertyChanged(nameof(MicrostructureEvents));
        RaisePropertyChanged(nameof(MicrostructureSummaries));
        RaisePropertyChanged(nameof(MicrostructureStatusText));
        RaisePropertyChanged(nameof(StageSummaryCards));
        RaisePropertyChanged(nameof(StageCompositionSegments));
        RaiseEpochProbProperties();
        RaiseStatPropertiesChanged();
        OnMicrostructureChanged();
        OnReviewRangeChanged();
    }

    public string? ResolveRequestedEeg() => string.IsNullOrWhiteSpace(selectedEegChannel) ? null : selectedEegChannel;
    public string? ResolveRequestedEog() => selectedEogSourceKey == AutoOptionId ? null : selectedEogSourceKey;
    public string? ResolveRequestedEmg() => selectedEmgSourceKey == AutoOptionId ? null : selectedEmgSourceKey;

    private void RaiseEpochProbProperties()
    {
        RaisePropertyChanged(nameof(CurrentEpoch));
        RaisePropertyChanged(nameof(CurrentProbabilities));
        RaisePropertyChanged(nameof(CurrentProbabilitySegments));
    }

    private void RaiseStatPropertiesChanged()
    {
        RaisePropertyChanged(nameof(TibText));
        RaisePropertyChanged(nameof(TstText));
        RaisePropertyChanged(nameof(SptText));
        RaisePropertyChanged(nameof(WasoText));
        RaisePropertyChanged(nameof(SeText));
        RaisePropertyChanged(nameof(SmeText));
        RaisePropertyChanged(nameof(SolText));
        RaisePropertyChanged(nameof(RemLatText));
    }

    private static string FormatClock(double seconds)
    {
        var ts = TimeSpan.FromSeconds(Math.Max(0, seconds));
        return $"{(int)ts.TotalHours:00}:{ts.Minutes:00}:{ts.Seconds:00}";
    }

    private static SolidColorBrush FreezeBrush(Color color)
    {
        var b = new SolidColorBrush(color);
        b.Freeze();
        return b;
    }
}
