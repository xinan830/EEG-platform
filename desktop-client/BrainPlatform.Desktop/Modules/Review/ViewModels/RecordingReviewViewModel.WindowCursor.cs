using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    private bool syncingFollowCursorFlag;

    internal ReviewPanelExecutionMode ResolveSlotExecutionMode(ReviewAnalysisCardViewModel slot)
    {
        var isExplicitWindowLocked =
            HasLockedWindow(slot.SourceAlgorithmId) ||
            (slot.AlgorithmId == "rbp" && RbpAnalysis.IsWindowLocked) ||
            slot.UnlockedPsdRunRequest is not null ||
            slot.UnlockedRbpRunRequest is not null ||
            slot.UnlockedStftRunRequest is not null;
        return ReviewPanelCursorPolicy.ResolveExecutionMode(slot.AlgorithmId, isExplicitWindowLocked);
    }

    internal ICommand? ResolveSlotRecomputeCommand(string algorithmId) => algorithmId switch
    {
        ConnectivityPanelId => RunConnectivityAnalysisCommand,
        SpecparamPanelId => RunSpecparamAnalysisCommand,
        EntropyPanelId => RunEntropyAnalysisCommand,
        PacPanelId => RunPacAnalysisCommand,
        SourceLocalizationPanelId => RunSourceLocalizationAnalysisCommand,
        MicrostatesPanelId => RunMicrostatesAnalysisCommand,
        DynamicConnectivityPanelId => RunDynamicConnectivityAnalysisCommand,
        EnvelopeCapPanelId => RunEnvelopeCapAnalysisCommand,
        GaussianHmmPanelId => RunGaussianHmmAnalysisCommand,
        _ => null,
    };

    internal void OnSlotFollowCursorChanged(ReviewAnalysisCardViewModel slot, bool follow)
    {
        if (syncingFollowCursorFlag) return;
        syncingFollowCursorFlag = true;
        try
        {
            switch (slot.AlgorithmId)
            {
                case SpecparamPanelId when SpecparamAnalysis.FollowCursor != follow:
                    SpecparamAnalysis.FollowCursor = follow;
                    break;
                case EntropyPanelId when EntropyAnalysis.FollowCursor != follow:
                    EntropyAnalysis.FollowCursor = follow;
                    break;
                case PacPanelId when PacAnalysis.FollowCursor != follow:
                    PacAnalysis.FollowCursor = follow;
                    break;
            }
        }
        finally
        {
            syncingFollowCursorFlag = false;
        }

        slot.UpdateCursorExpiration(PositionSeconds);
        if (follow && !slot.IsClosed && !HasLockedWindow(slot.SourceAlgorithmId) &&
            !isTimelineDragging && !LinkCoordinator.IsProgrammaticSyncActive)
        {
            _ = RefreshWindowedSlotForCursorAsync(slot);
        }
    }

    internal void SyncFollowCursorFromViewModel(ReviewAnalysisCardViewModel slot, bool follow)
    {
        if (syncingFollowCursorFlag) return;
        syncingFollowCursorFlag = true;
        try
        {
            slot.SetFollowCursorSilently(follow);
        }
        finally
        {
            syncingFollowCursorFlag = false;
        }

        slot.UpdateCursorExpiration(PositionSeconds);
        if (follow && !slot.IsClosed && !HasLockedWindow(slot.SourceAlgorithmId) &&
            !isTimelineDragging && !LinkCoordinator.IsProgrammaticSyncActive)
        {
            _ = RefreshWindowedSlotForCursorAsync(slot);
        }
    }

    internal Task RefreshWindowedSlotForCursorAsync(ReviewAnalysisCardViewModel slot) => slot.AlgorithmId switch
    {
        ConnectivityPanelId => RefreshConnectivitySlotAsync(slot, debounce: false),
        SpecparamPanelId => RefreshSpecparamSlotAsync(slot, debounce: false),
        EntropyPanelId => RefreshEntropySlotAsync(slot, debounce: false),
        PacPanelId => RefreshPacSlotAsync(slot, debounce: false),
        SourceLocalizationPanelId => RefreshSourceLocalizationSlotAsync(slot, debounce: false),
        MicrostatesPanelId => RefreshMicrostatesSlotAsync(slot, debounce: false),
        DynamicConnectivityPanelId => RefreshDynamicConnectivitySlotAsync(slot, debounce: false),
        EnvelopeCapPanelId => RefreshEnvelopeCapSlotAsync(slot, debounce: false),
        GaussianHmmPanelId => RefreshGaussianHmmSlotAsync(slot, debounce: false),
        _ => Task.CompletedTask,
    };

    internal void CancelWindowedSlotForDrag(ReviewAnalysisCardViewModel slot)
    {
        if (HasLockedWindow(slot.SourceAlgorithmId) || !slot.FollowCursor) return;
        const string message = "游标拖动中，等待目标窗口。";
        switch (slot.AlgorithmId)
        {
            case ConnectivityPanelId: CancelConnectivityRequest(message); break;
            case SpecparamPanelId: CancelSpecparamRequest(message); break;
            case EntropyPanelId: CancelEntropyRequest(message); break;
            case PacPanelId: CancelPacRequest(message); break;
            case SourceLocalizationPanelId: CancelSourceLocalizationRequest(message); break;
            case MicrostatesPanelId: CancelMicrostatesRequest(message); break;
            case DynamicConnectivityPanelId: CancelDynamicConnectivityRequest(message); break;
            case EnvelopeCapPanelId: CancelEnvelopeCapRequest(message); break;
            case GaussianHmmPanelId: CancelGaussianHmmRequest(message); break;
        }
    }

    internal void UpdateIntervalStateChartCursor(ReviewAnalysisCardViewModel slot, double seconds)
    {
        switch (slot.AlgorithmId)
        {
            case DynamicConnectivityPanelId: DynamicConnectivityAnalysis.CursorSeconds = seconds; break;
            case EnvelopeCapPanelId: EnvelopeCapAnalysis.CursorSeconds = seconds; break;
            case GaussianHmmPanelId: GaussianHmmAnalysis.CursorSeconds = seconds; break;
            case MicrostatesPanelId: UpdateMicrostatesCursor(seconds); break;
        }
    }

    internal bool HandleWindowedSlotCursorInteraction(ReviewAnalysisCardViewModel slot)
    {
        if (!slot.SupportsWindowCursorControl) return false;
        if (HasLockedWindow(slot.SourceAlgorithmId)) return true;
        if (ReviewPanelCursorPolicy.IsIntervalStatePanel(slot.AlgorithmId))
            UpdateIntervalStateChartCursor(slot, PositionSeconds);
        if (slot.FollowCursor)
            _ = RefreshWindowedSlotForCursorAsync(slot);
        else
            slot.UpdateCursorExpiration(PositionSeconds);
        return true;
    }

    internal bool HandleWindowedSlotPlaybackAdvance(ReviewAnalysisCardViewModel slot)
    {
        if (!slot.SupportsWindowCursorControl) return false;
        if (HasLockedWindow(slot.SourceAlgorithmId)) return true;
        if (ReviewPanelCursorPolicy.IsIntervalStatePanel(slot.AlgorithmId))
            UpdateIntervalStateChartCursor(slot, PositionSeconds);
        slot.UpdateCursorExpiration(PositionSeconds);
        return true;
    }
}
