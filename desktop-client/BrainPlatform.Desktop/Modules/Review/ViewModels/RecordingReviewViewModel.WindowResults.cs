using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

// ConfigurationRevision includes preprocessing changes. Window position is
// tracked separately so manual mode can compare the last completed interval.
internal sealed record ReviewWindowInputs(long ConfigurationRevision, long MontageRevision, object Options);

public sealed partial class RecordingReviewViewModel
{
    private bool CanFreezeDisplayedResult(ReviewAnalysisCardViewModel slot)
    {
        if (slot.IsClosed || slot.IsStale || slot.IsAnalysisLoading || Preprocessing.AreScientificInputsBlocked)
            return false;
        if (slot.SupportsWindowCursorControl && !HasCurrentWindowInputs(slot)) return false;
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
        if (span <= 0 || span >= DurationSeconds) return (0d, DurationSeconds);
        var start = Math.Clamp(cursor - span * 0.5d, 0d, DurationSeconds - span);
        return (start, Math.Min(DurationSeconds, start + span));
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

    private (double Start, double End) BeginWindowRequest(ReviewAnalysisCardViewModel slot)
    {
        var range = ResolveCursorRange(slot.AlgorithmId, PositionSeconds);
        slot.RequestedRange = range;
        slot.RequestedInputs = CaptureWindowInputs(slot);
        return range;
    }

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

    private bool HasPendingWindowRequest(string panel) => panel switch
    {
        ConnectivityPanelId => connectivityCancellation is { IsCancellationRequested: false },
        SpecparamPanelId => specparamCancellation is { IsCancellationRequested: false },
        EntropyPanelId => entropyCancellation is { IsCancellationRequested: false },
        PacPanelId => pacCancellation is { IsCancellationRequested: false },
        SourceLocalizationPanelId => sourceLocCancellation is { IsCancellationRequested: false },
        MicrostatesPanelId => microstatesCancellation is { IsCancellationRequested: false },
        DynamicConnectivityPanelId => dynConnCancellation is { IsCancellationRequested: false },
        EnvelopeCapPanelId => envCapCancellation is { IsCancellationRequested: false },
        GaussianHmmPanelId => hmmCancellation is { IsCancellationRequested: false },
        _ => false,
    };

    internal bool NeedsWindowRefresh(ReviewAnalysisCardViewModel slot, double cursor)
    {
        var pending = HasPendingWindowRequest(slot.AlgorithmId);
        if (slot.RequestedRange is not { } requested) return !pending;
        if (!pending && (!slot.HasComputedWindowRange || slot.IsStale)) return true;
        return requested != ResolveCursorRange(slot.AlgorithmId, cursor);
    }
}
