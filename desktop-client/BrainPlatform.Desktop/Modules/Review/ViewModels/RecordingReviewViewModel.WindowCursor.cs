using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    private bool syncingFollowCursorFlag;

    internal ReviewPanelExecutionMode ResolveSlotExecutionMode(ReviewAnalysisCardViewModel slot)
    {
        var isExplicitWindowLocked = HasLockedWindow(slot.AlgorithmId) ||
            (slot.AlgorithmId == "rbp" && RbpAnalysis.IsWindowLocked);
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

        UpdateWindowFollow(slot);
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

        UpdateWindowFollow(slot);
    }

    private void UpdateWindowFollow(ReviewAnalysisCardViewModel slot) => _ = UpdateWindowFollowAsync(slot);

    private Task UpdateWindowFollowAsync(ReviewAnalysisCardViewModel slot)
    {
        slot.UpdateCursorExpiration(PositionSeconds, IsPlaying);
        if (slot.FollowCursor && !slot.IsClosed && !isDisposing && !HasLockedWindow(slot.AlgorithmId) &&
            !isTimelineDragging && !IsPlaying && !LinkCoordinator.IsProgrammaticSyncActive &&
            !Preprocessing.AreScientificInputsBlocked && slot.NeedsCursorCatchUp(PositionSeconds))
            return RefreshWindowedSlotForCursorAsync(slot);
        return Task.CompletedTask;
    }

    internal void ResetFollowCursorOnSlotClear(string algorithmId)
    {
        if (syncingFollowCursorFlag) return;
        syncingFollowCursorFlag = true;
        try
        {
            switch (algorithmId)
            {
                case SpecparamPanelId: SpecparamAnalysis.FollowCursor = false; break;
                case EntropyPanelId: EntropyAnalysis.FollowCursor = false; break;
                case PacPanelId: PacAnalysis.FollowCursor = false; break;
            }
        }
        finally
        {
            syncingFollowCursorFlag = false;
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
        if (HasLockedWindow(slot.AlgorithmId) || !slot.FollowCursor ||
            !HasPendingWindowRequest(slot.AlgorithmId)) return;
        slot.ClearComputedWindowRange();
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
        if (HasLockedWindow(slot.AlgorithmId)) return true;
        if (ReviewPanelCursorPolicy.IsIntervalStatePanel(slot.AlgorithmId))
            UpdateIntervalStateChartCursor(slot, PositionSeconds);
        UpdateWindowFollow(slot);
        return true;
    }

    internal bool HandleWindowedSlotPlaybackAdvance(ReviewAnalysisCardViewModel slot)
    {
        if (!slot.SupportsWindowCursorControl) return false;
        if (HasLockedWindow(slot.AlgorithmId)) return true;
        if (ReviewPanelCursorPolicy.IsIntervalStatePanel(slot.AlgorithmId))
            UpdateIntervalStateChartCursor(slot, PositionSeconds);
        slot.UpdateCursorExpiration(PositionSeconds, IsPlaying);
        return true;
    }

    internal void HandlePlaybackStoppedOrPaused()
    {
        foreach (var slot in OpenAnalysisSlots)
        {
            if (slot.IsClosed || !slot.SupportsWindowCursorControl || HasLockedWindow(slot.AlgorithmId))
                continue;
            UpdateWindowFollow(slot);
        }
        foreach (var source in LinkCoordinator.SnapshotAllStates().Values
                     .Where(s => s.FollowScope != LinkFieldScope.None)
                     .Select(s => s.SourcePanelId).Distinct(StringComparer.Ordinal))
            if (GetOpenSlot(source) is { IsClosed: false } slot &&
                ResolveSlotExecutionMode(slot) == ReviewPanelExecutionMode.FullRunLookup)
                _ = NotifyLinkSourceChangedAsync(source);
        FlushDeferredLinkResults();
    }
}
