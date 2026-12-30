using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

// ConfigurationRevision includes preprocessing changes. Window position is
// tracked separately so manual mode can compare the last completed interval.
internal sealed record ReviewWindowInputs(long ConfigurationRevision, long MontageRevision, object Options);

public sealed partial class RecordingReviewViewModel
{
    private void RememberLinkResult(string panel, ReviewAnalysisCardViewModel slot, double start, double end)
    {
        if (slot.IsClosed) return;
        slot.SetComputedWindowRange(start, end, PositionSeconds);
        if (!slot.HasComputedWindowRange) return;
        ReconcileSessionResult(slot);
        if (IsPlaying || isTimelineDragging) LinkDispatch.Defer(panel);
        else
        {
            _ = NotifyLinkSourceChangedAsync(panel);
        }
    }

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
        if (GetOpenSlot(panelId) is { } source && ReviewInputNotice.ForWindow(source.CurrentWindow) is { } notice
            && source.CurrentWindow?.Status != "available") return notice;
        if (GetOpenSlot(panelId)?.TopomapFailure is { } mapNotice) return mapNotice;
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

    // Keep the requested sample grid through dispatch, including fractional offsets.
    private ReviewLinkedWindow ResolveCursorRange(string panel, double cursor)
    {
        if (TryGetLockedWindow(panel, out var locked) && locked is not null)
            return locked.OnSampleGrid();
        var span = panel switch
        {
            ConnectivityPanelId => ConnectivityAnalysis.SelectedWindowSeconds,
            SpecparamPanelId => SpecparamAnalysis.SelectedWindowSeconds,
            EntropyPanelId => EntropyAnalysis.SelectedWindowSeconds,
            PacPanelId => PacAnalysis.SelectedWindowSeconds,
            SourceLocalizationPanelId => SourceLocalizationAnalysis.SelectedIntervalSeconds,
            MicrostatesPanelId => MicrostatesAnalysis.SelectedWindowSeconds,
            DynamicConnectivityPanelId => DynamicConnectivityAnalysis.SelectedIntervalSeconds,
            EnvelopeCapPanelId => EnvelopeCapAnalysis.SelectedIntervalSeconds,
            GaussianHmmPanelId => GaussianHmmAnalysis.SelectedIntervalSeconds,
            _ => throw new ArgumentException("未知按窗分析面板。", nameof(panel)),
        };
        if (span == 0 && panel is DynamicConnectivityPanelId or EnvelopeCapPanelId or GaussianHmmPanelId)
            span = DurationSeconds;
        return ReviewWindowResolver.FromCursor(cursor, span, DurationSeconds, AnalysisSampleRate);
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
            slot.RequestedRange is { } requested && requested.StartSeconds == locked.StartSeconds &&
            requested.EndSeconds == locked.EndSeconds);

    private static ReviewLinkedWindow BeginWindowRequest(ReviewAnalysisCardViewModel slot) =>
        slot.RequestedRange ?? throw new InvalidOperationException("分析请求已失效。");

    private (double Start, double End, double Span) BeginCenteredWindow(ReviewAnalysisCardViewModel slot)
    {
        var range = BeginWindowRequest(slot);
        return (range.StartSeconds, range.EndSeconds, range.DurationSeconds);
    }

    private (double Start, double? End) BeginStateInterval(ReviewAnalysisCardViewModel slot)
    {
        var range = BeginWindowRequest(slot);
        var wholeRecording = !HasLockedWindow(slot.AlgorithmId) &&
            range.StartSeconds == 0 && range.EndSeconds == DurationSeconds;
        return (range.StartSeconds, wholeRecording ? null : range.EndSeconds);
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
            : range.EndSeconds > DurationSeconds
            ? $"所选窗口 {range.DurationSeconds:0.######} s 超出录音时长 {DurationSeconds:0.######} s，请缩短窗口。"
            : ReviewWindowResolver.DurationError(panel, range.DurationSeconds, ResolveSourceBand(panel)?.BandId,
                DynamicConnectivityAnalysis.SelectedWindowSeconds, DynamicConnectivityAnalysis.SelectedStepSeconds);
        string? CheckMontage(RegisteredRecording recording)
        {
            if (UsesOriginalInput && ImportedSelection is null && AnalysisMontageEligibility.MinimumSites(panel) > 0)
                return RawReferenceHint;
            try { return AnalysisMontageEligibility.BlockReason(panel, ResolveRequiredAnalysisMontage(recording)); }
            catch (ReviewInputMappingException ex) { return ex.Message; }
        }
        void Block(string reason)
        {
            slot.ClearComputedWindowRange();
            clear(reason);
            slot.AnalysisPreparationText = reason;
            slot.ReportInputBlock(reason);
            RaiseActiveSlotPreparationIfSame(slot);
        }
        if (error == null && analysisRecording != null) error = CheckMontage(analysisRecording);
        if (error != null)
        {
            lane.Cancel();
            Block(error);
            return Task.CompletedTask;
        }
        var key = new ReviewWindowRequestLane.Key(slot, range, CaptureWindowInputs(slot), external);
        // Source localization registers only after its independent model gate opens.
        var lazyCheck = analysisRecording == null && panel != SourceLocalizationPanelId &&
            AnalysisMontageEligibility.MinimumSites(panel) > 0;
        return lane.Schedule(key, force, debounce, analysisLifetime.Token, lazyCheck ? RegisterAndCompute : compute);

        async Task RegisterAndCompute(CancellationToken token)
        {
            var recording = await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
            if (slot.IsClosed || token.IsCancellationRequested) return;
            if (CheckMontage(recording) is { } reason) Block(reason);
            else await compute(token);
        }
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
