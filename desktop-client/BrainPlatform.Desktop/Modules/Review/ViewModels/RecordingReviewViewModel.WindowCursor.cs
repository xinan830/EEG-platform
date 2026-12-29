using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    private bool syncingFollowCursorFlag;

    internal bool HasPresentedLookup(ReviewAnalysisCardViewModel slot) =>
        slot.IsSleepStaging ? SleepStagingAnalysis.HasResult :
        slot.IsSpectralInspection ? slot.PreparedSpectralWindow != null : HasFullRunPresentation(slot);

    internal async Task RetryPanelAsync(ReviewAnalysisCardViewModel slot)
    {
        if (slot.IsClosed || isDisposing || slot.IsPanelLoading) return;
        var current = LinkCoordinator.GetTargetState(slot.AlgorithmId);
        if (slot.DispatchFailed && slot.IsStale && current is { FollowsTime: true } &&
            GetOpenSlot(current.SourcePanelId) is { } source)
        {
            if (CanFreezeDisplayedResult(source))
                await NotifyLinkSourceChangedAsync(current.SourcePanelId);
            else
                slot.ReportDispatchFailure("请先重新计算联动来源窗口。");
            return;
        }
        slot.ClearDispatchFailure();
        if (slot.SupportsWindowCursorControl)
        {
            await RefreshWindowedSlotForCursorAsync(slot, force: true);
            return;
        }
        if (!HasLockedWindow(slot.AlgorithmId))
        {
            await PrepareSlotAsync(slot, analysisLifetime.Token);
            return;
        }

        var link = LinkCoordinator.GetTargetState(slot.AlgorithmId);
        await RebindLinkedRunAsync(slot);
        await slot.PendingTopomap;
        if (slot.IsClosed || link != LinkCoordinator.GetTargetState(slot.AlgorithmId)) return;
        if (CanFreezeDisplayedResult(slot)) await NotifyLinkSourceChangedAsync(slot.AlgorithmId);
        else if (!slot.DispatchFailed) slot.ReportDispatchFailure(SourceFailureMessage(slot.AlgorithmId));
    }

    internal ReviewPanelExecutionMode ResolveSlotExecutionMode(ReviewAnalysisCardViewModel slot)
    {
        var isExplicitWindowLocked = HasLockedWindow(slot.AlgorithmId) ||
            (slot.AlgorithmId == "rbp" && RbpAnalysis.IsWindowLocked);
        return ReviewPanelCursorPolicy.ResolveExecutionMode(slot.AlgorithmId, isExplicitWindowLocked);
    }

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

    internal Task RefreshWindowedSlotForCursorAsync(ReviewAnalysisCardViewModel slot,
        bool force = false, CancellationToken token = default) => slot.AlgorithmId switch
    {
        ConnectivityPanelId => RefreshConnectivitySlotAsync(slot, forceRefresh: force, externalToken: token),
        SpecparamPanelId => RefreshSpecparamSlotAsync(slot, forceRefresh: force, externalToken: token),
        EntropyPanelId => RefreshEntropySlotAsync(slot, forceRefresh: force, externalToken: token),
        PacPanelId => RefreshPacSlotAsync(slot, forceRefresh: force, externalToken: token),
        SourceLocalizationPanelId => RefreshSourceLocalizationSlotAsync(slot, forceRefresh: force, externalToken: token),
        MicrostatesPanelId => RefreshMicrostatesSlotAsync(slot, externalToken: token),
        DynamicConnectivityPanelId => RefreshDynamicConnectivitySlotAsync(slot, forceRefresh: force, externalToken: token),
        EnvelopeCapPanelId => RefreshEnvelopeCapSlotAsync(slot, forceRefresh: force, externalToken: token),
        GaussianHmmPanelId => RefreshGaussianHmmSlotAsync(slot, forceRefresh: force, externalToken: token),
        _ => Task.CompletedTask,
    };

    // Manual sources retain their accepted interval across a drag. Cancelling
    // their followers would strand the target with no new source notification.
    private bool IsCursorDependentSource(string target)
    {
        while (LinkCoordinator.GetTargetState(target) is { FollowsTime: true } link)
        {
            if (GetOpenSlot(link.SourcePanelId) is not { } parent) return false;
            if (parent.TimeControl == ReviewTimeControl.MainCursor) return true;
            if (parent.TimeControl == ReviewTimeControl.Independent)
                return parent.SupportsWindowCursorControl ? parent.FollowCursor :
                    parent.AlgorithmId != "psd" || !PsdAnalysis.IsSummaryScopeSelected;
            target = parent.AlgorithmId;
        }
        return false;
    }

    internal void CancelWindowedSlotForDrag(ReviewAnalysisCardViewModel slot)
    {
        var followsCursor = slot.TimeControl switch
        {
            ReviewTimeControl.MainCursor => true,
            ReviewTimeControl.FollowSource => IsCursorDependentSource(slot.AlgorithmId),
            ReviewTimeControl.Independent => slot.FollowCursor,
            _ => false
        };
        if (!followsCursor || !HasPendingWindowRequest(slot.AlgorithmId)) return;
        slot.ClearComputedWindowRange();
        TryCancelStandaloneRequest(slot, "游标拖动中，等待目标窗口。");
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

    // All navigation and explicit link commits enter here. Playback ticks stay
    // synchronous; only explicit commits return pending work.
    private Task DispatchCursor(ReviewCursorDispatchEvent action, LinkCommit? commit = null)
    {
        if (isDisposing) return Task.CompletedTask;
        if (action == ReviewCursorDispatchEvent.LinkApplied)
            return CommitLinksAsync(commit ?? throw new ArgumentNullException(nameof(commit)));
        if (action == ReviewCursorDispatchEvent.DragPreview)
        {
            CancelCursorWorkForPreview();
            return Task.CompletedTask;
        }
        if (action != ReviewCursorDispatchEvent.PlaybackAdvanced)
            AdvanceLinkedCursorWindows();
        var generation = playback.Snapshot.Generation;
        foreach (var slot in OpenAnalysisSlots)
            DispatchCursorToSlot(slot, action, generation);
        if (action == ReviewCursorDispatchEvent.Paused)
            PublishLookupFollowers();
        if (action != ReviewCursorDispatchEvent.PlaybackAdvanced)
            FlushDeferredLinkResults();
        return Task.CompletedTask;
    }

    private void PublishLookupFollowers()
    {
        foreach (var source in LinkCoordinator.SnapshotAllStates().Values
                     .Where(s => s.FollowScope != LinkFieldScope.None)
                     .Select(s => s.SourcePanelId).Distinct(StringComparer.Ordinal))
            if (GetOpenSlot(source) is { IsClosed: false } slot &&
                ResolveSlotExecutionMode(slot) == ReviewPanelExecutionMode.FullRunLookup)
                _ = NotifyLinkSourceChangedAsync(source);
    }

    private void DispatchCursorToSlot(
        ReviewAnalysisCardViewModel slot,
        ReviewCursorDispatchEvent dispatchEvent,
        long generation)
    {
        if (detachedSpectra.Remove(slot.AlgorithmId) && !HasLockedWindow(slot.AlgorithmId))
        {
            _ = RetryDetachedSpectrumAsync(slot);
            return;
        }
        if (HasLockedWindow(slot.AlgorithmId))
        {
            slot.UpdateLinkedPlayback(IsPlaying);
            return;
        }
        if (dispatchEvent == ReviewCursorDispatchEvent.PlaybackAdvanced
            ? HandleWindowedSlotPlaybackAdvance(slot)
            : HandleWindowedSlotCursorInteraction(slot)) return;
        if (slot.IsSleepStaging)
        {
            UpdateSleepStagingCursor(PositionSeconds);
            return;
        }
        if (slot.IsSpikeNet2Ied)
        {
            UpdateSpikeNet2Cursor(PositionSeconds);
            return;
        }
        if (slot.IsSpectralInspection)
        {
            _ = RequestSpectralWindowAsync(
                slot,
                PositionSeconds,
                playbackAdvance: dispatchEvent == ReviewCursorDispatchEvent.PlaybackAdvanced);
            return;
        }
        if (dispatchEvent == ReviewCursorDispatchEvent.PlaybackAdvanced)
        {
            if (!HandleFullRunCursorUpdate(slot, PositionSeconds, generation,
                    (binding, seconds, currentGeneration) =>
                        binding.OnPlaybackCursorAdvanced(seconds, currentGeneration)))
                slot.Binding?.OnPlaybackCursorAdvanced(PositionSeconds, generation);
            return;
        }
        if (!HandleFullRunCursorUpdate(slot, PositionSeconds, generation,
                dispatchEvent == ReviewCursorDispatchEvent.DragCompleted
                    ? (binding, seconds, currentGeneration) =>
                        binding.OnCursorDragCompleted(seconds, currentGeneration)
                    : (binding, seconds, currentGeneration) =>
                        binding.OnCursorPositionSelected(seconds, currentGeneration)))
            if (dispatchEvent == ReviewCursorDispatchEvent.DragCompleted)
                slot.Binding?.OnCursorDragCompleted(PositionSeconds, generation);
            else
                slot.Binding?.OnCursorPositionSelected(PositionSeconds, generation);
    }
}
