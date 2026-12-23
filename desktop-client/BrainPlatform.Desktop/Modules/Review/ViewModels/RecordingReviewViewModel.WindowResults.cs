using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

// ConfigurationRevision includes preprocessing changes. Window position is
// tracked separately so manual mode can compare the last completed interval.
internal sealed record ReviewWindowInputs(long ConfigurationRevision, long MontageRevision, object Options);

public sealed partial class RecordingReviewViewModel
{
    private bool MatchesLockedRange(ReviewAnalysisCardViewModel slot, double? start, double? end) =>
        !TryGetLockedWindow(slot.AlgorithmId, out var locked) || locked is null ||
        (start is double from && end is double to &&
         Math.Abs(from - locked.StartSeconds) <= 1e-6 && Math.Abs(to - locked.EndSeconds) <= 1e-6);

    private bool HasAcceptedSpectralWindow(ReviewAnalysisCardViewModel slot)
    {
        if (!TryGetLockedWindow(slot.AlgorithmId, out var locked) || locked is null) return true;
        if (slot.CurrentWindow is not { Status: "available", Window: { } actual } response ||
            !MatchesLockedRange(slot, response.WindowStartSeconds, response.WindowEndSeconds)) return false;
        var expected = locked.OnSampleGrid();
        return actual.StartSample == expected.StartSample && actual.EndSample == expected.EndSample;
    }

    internal bool HasAcceptedLinkSource(string id) =>
        GetOpenSlot(id) is { } slot && CanFreezeDisplayedResult(slot) && ResolveSourceWindow(id, slot).IsValid;

    internal bool NeedsLockedSourceRetry(string panelId) =>
        panelId is "rbp" or "psd" or "stft" && HasLockedWindow(panelId) &&
        GetOpenSlot(panelId) is { } slot && !CanFreezeDisplayedResult(slot);

    internal string SourceFailureMessage(string panelId)
    {
        if (panelId == "rbp" && GetOpenSlot(panelId) is { } slot)
        {
            var reason = slot.CurrentWindow is null ? slot.AnalysisStatusText :
                !RbpAnalysis.HasResult ? RbpAnalysis.StatusText :
                RbpAnalysis.IsTopomapSelected ? "地形图未就绪或与锁定区间不一致。" : "结果与锁定区间不一致。";
            return $"RBP 未更新目标：{reason} 可再次确认应用。";
        }
        return "来源面板未完成计算，未更新目标。请检查来源结果后重试。";
    }

    private bool CanFreezeDisplayedResult(ReviewAnalysisCardViewModel slot)
    {
        if (slot.IsClosed || slot.IsStale || slot.DispatchFailed || slot.IsAnalysisLoading || slot.AwaitingTopomap || Preprocessing.AreScientificInputsBlocked)
            return false;
        if (slot.SupportsWindowCursorControl && !HasCurrentWindowInputs(slot)) return false;
        if (slot.AlgorithmId is "rbp" or "psd" or "stft" && !HasAcceptedSpectralWindow(slot)) return false;
        return slot.AlgorithmId switch
        {
            "psd" => PsdAnalysis.DisplayedWindowRange is not null &&
                (PsdAnalysis.IsTopomapSelected ? PsdAnalysis.Topomap?.Status == "ready" : PsdAnalysis.HasResult),
            "rbp" => RbpAnalysis.IsTopomapSelected ? RbpAnalysis.Topomap?.Status == "ready" : RbpAnalysis.HasResult,
            "stft" => StftAnalysis.HasResult,
            ConnectivityPanelId => ConnectivityAnalysis.HasData,
            SpecparamPanelId => SpecparamAnalysis.CanExport,
            EntropyPanelId => EntropyAnalysis.CanExport,
            PacPanelId => PacAnalysis.CanExport,
            SourceLocalizationPanelId => SourceLocalizationAnalysis.CanExport,
            MicrostatesPanelId => MicrostatesAnalysis.CanExport,
            DynamicConnectivityPanelId => DynamicConnectivityAnalysis.CanExport,
            EnvelopeCapPanelId => EnvelopeCapAnalysis.CanExport,
            GaussianHmmPanelId => GaussianHmmAnalysis.CanExport,
            _ => false,
        };
    }

    // A solver can trim a recording or return only complete epochs. Compare the
    // requested interval for scheduling, but show and freeze the returned interval.
    private (double Start, double End) ResolveCursorRange(string panel, double cursor)
    {
        if (TryGetLockedWindow(panel, out var locked) && locked is not null)
            return (locked.StartSeconds, locked.EndSeconds);
        var span = panel switch
        {
            ConnectivityPanelId => Math.Max(2d, ConnectivityAnalysis.SelectedWindowSeconds),
            SpecparamPanelId => Math.Max(4d, SpecparamAnalysis.SelectedWindowSeconds),
            EntropyPanelId => Math.Max(20d, EntropyAnalysis.SelectedWindowSeconds),
            PacPanelId => Math.Max(10d, PacAnalysis.SelectedWindowSeconds),
            SourceLocalizationPanelId => Math.Clamp(SourceLocalizationAnalysis.SelectedIntervalSeconds, 4d, 60d),
            MicrostatesPanelId => Math.Max(10d, MicrostatesAnalysis.SelectedWindowSeconds),
            DynamicConnectivityPanelId => DynamicConnectivityAnalysis.SelectedIntervalSeconds,
            EnvelopeCapPanelId => EnvelopeCapAnalysis.SelectedIntervalSeconds,
            GaussianHmmPanelId => GaussianHmmAnalysis.SelectedIntervalSeconds,
            _ => throw new ArgumentException("未知按窗分析面板。", nameof(panel)),
        };
        var resolved = ReviewWindowResolver.Centered(cursor, span, DurationSeconds, AnalysisSampleRate);
        return (resolved.StartSeconds, resolved.EndSeconds);
    }

    private ReviewWindowInputs CaptureWindowInputs(ReviewAnalysisCardViewModel slot) =>
        new(slot.ConfigurationRevision, montageSelection.Revision, slot.AlgorithmId switch
        {
            ConnectivityPanelId => (ConnectivityAnalysis.SelectedWindowSeconds,
                ConnectivityAnalysis.SelectedBand, ConnectivityAnalysis.SelectedMetric),
            SpecparamPanelId => (SpecparamAnalysis.SelectedWindowSeconds, SpecparamAnalysis.ResolveSelectedFreqBounds(),
                SpecparamAnalysis.SelectedAperiodicMode, SpecparamAnalysis.SelectedMaxPeaks),
            EntropyPanelId => EntropyAnalysis.SelectedWindowSeconds,
            PacPanelId => (PacAnalysis.SelectedWindowSeconds, PacAnalysis.SelectedSurrogateCount, PacAnalysis.SelectedChannel),
            MicrostatesPanelId => (MicrostatesAnalysis.SelectedWindowSeconds, MicrostatesAnalysis.SelectedClusterCount,
                MicrostatesAnalysis.SelectedBandpass, MicrostatesAnalysis.SelectedMinSegmentMs),
            SourceLocalizationPanelId => (SourceLocalizationAnalysis.SelectedIntervalSeconds, SourceLocalizationAnalysis.SelectedSnr,
                SourceLocalizationAnalysis.SelectedMaxTimePoints, ResolveSourceBand(SourceLocalizationPanelId)),
            DynamicConnectivityPanelId => (DynamicConnectivityAnalysis.SelectedIntervalSeconds,
                DynamicConnectivityAnalysis.SelectedBand, DynamicConnectivityAnalysis.SelectedMetric,
                DynamicConnectivityAnalysis.SelectedWindowSeconds, DynamicConnectivityAnalysis.SelectedStepSeconds,
                DynamicConnectivityAnalysis.SelectedStateCount, DynamicConnectivityAnalysis.StandardizeEdges,
                DynamicConnectivityAnalysis.RandomSeed),
            EnvelopeCapPanelId => (EnvelopeCapAnalysis.SelectedIntervalSeconds, EnvelopeCapAnalysis.SelectedBand,
                EnvelopeCapAnalysis.SelectedBinMs, EnvelopeCapAnalysis.SelectedStandardizeMode, EnvelopeCapAnalysis.SelectedFrameSelectionMode,
                EnvelopeCapAnalysis.SelectedStateCount, EnvelopeCapAnalysis.RandomSeed),
            GaussianHmmPanelId => (GaussianHmmAnalysis.SelectedIntervalSeconds, GaussianHmmAnalysis.SelectedBand,
                GaussianHmmAnalysis.SelectedBinMs, GaussianHmmAnalysis.SelectedStandardizeMode, GaussianHmmAnalysis.SelectedCovarianceType,
                GaussianHmmAnalysis.SelectedStateCount, GaussianHmmAnalysis.RandomSeed),
            _ => throw new ArgumentOutOfRangeException(nameof(slot))
        });

    private bool HasCurrentWindowInputs(ReviewAnalysisCardViewModel slot) =>
        slot.HasComputedWindowRange && slot.RequestedInputs == CaptureWindowInputs(slot) &&
        (!TryGetLockedWindow(slot.AlgorithmId, out var locked) || locked is null ||
            slot.RequestedRange == (locked.StartSeconds, locked.EndSeconds));

    private static (double Start, double End) BeginWindowRequest(ReviewAnalysisCardViewModel slot) =>
        slot.RequestedRange ?? throw new InvalidOperationException("分析请求已失效。");

    private (double Start, double End, double Span) BeginCenteredWindow(ReviewAnalysisCardViewModel slot)
    {
        var range = BeginWindowRequest(slot);
        return (range.Start, range.End, range.End - range.Start);
    }

    private (double Start, double? End) BeginStateInterval(ReviewAnalysisCardViewModel slot)
    {
        var range = BeginWindowRequest(slot);
        var wholeRecording = !HasLockedWindow(slot.AlgorithmId) && range == (0d, DurationSeconds);
        return (range.Start, wholeRecording ? null : range.End);
    }

    private readonly Dictionary<string, ReviewWindowRequestLane> solverLanes = new(StringComparer.Ordinal);

    private ReviewWindowRequestLane SolverLane(string panel)
    {
        if (!solverLanes.TryGetValue(panel, out var lane))
            solverLanes.Add(panel, lane = new());
        return lane;
    }

    private bool HasPendingWindowRequest(string panel) => solverLanes.GetValueOrDefault(panel)?.IsBusy == true;

    private bool CanScheduleWindow(ReviewAnalysisCardViewModel slot, string panel, bool playbackAdvance, bool force) =>
        !slot.IsClosed && !isDisposing && slot.AlgorithmId == panel && !isTimelineDragging &&
        (!playbackAdvance || force || (!IsPlaying && slot.NeedsCursorCatchUp(PositionSeconds)));

    private Task ScheduleWindowAsync(ReviewAnalysisCardViewModel slot, bool debounce, bool force,
        CancellationToken external, Action<string> clear, Func<CancellationToken, Task> compute)
    {
        var panel = slot.AlgorithmId;
        var lane = SolverLane(panel);
        var range = ResolveCursorRange(panel, PositionSeconds);
        var error = Preprocessing.AreScientificInputsBlocked
            ? (Preprocessing.HasUnsavedChannelIdentities ? "通道身份尚未保存，分析已暂停。" : Preprocessing.ReferenceStatusText)
            : ReviewWindowResolver.DurationError(panel, range.End - range.Start, ResolveSourceBand(panel)?.BandId,
                DynamicConnectivityAnalysis.SelectedWindowSeconds, DynamicConnectivityAnalysis.SelectedStepSeconds);
        if (error != null)
        {
            lane.Cancel();
            slot.ClearComputedWindowRange();
            clear(error);
            slot.AnalysisPreparationText = error;
            slot.ReportDispatchFailure(error);
            RaiseActiveSlotPreparationIfSame(slot);
            return Task.CompletedTask;
        }
        var key = new ReviewWindowRequestLane.Key(slot, range, CaptureWindowInputs(slot), external);
        return lane.Schedule(key, force, debounce, analysisLifetime.Token, compute);
    }

    internal bool NeedsWindowRefresh(ReviewAnalysisCardViewModel slot, double cursor)
    {
        var pending = HasPendingWindowRequest(slot.AlgorithmId);
        if (pending)
            return !SolverLane(slot.AlgorithmId).Matches(slot, ResolveCursorRange(slot.AlgorithmId, cursor));
        if (slot.RequestedRange is not { } requested) return true;
        if (!slot.HasComputedWindowRange || slot.IsStale) return true;
        return requested != ResolveCursorRange(slot.AlgorithmId, cursor);
    }
}
