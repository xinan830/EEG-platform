using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    private ReviewLinkDispatchState LinkDispatch => LinkCoordinator.Dispatch;

    private void InvalidateLinkedSourceMotion(string source) => LinkDispatch.Invalidate(source);

    private void CancelLinkedSourceMotionsForDrag()
    {
        var sources = LinkDispatch.Moving
            .Concat(LinkCoordinator.SnapshotAllStates().Values
                .Where(state => LinkCoordinator.IsMovingSource(state.SourcePanelId))
                .Select(state => state.SourcePanelId))
            .Distinct(StringComparer.Ordinal);
        foreach (var source in sources)
        {
            InvalidateLinkedSourceMotion(source);
            if (GetOpenSlot(source) is not { } slot || source is not ("rbp" or "psd" or "stft")) continue;
            slot.RebindCancellation?.Cancel();
            slot.PreparationCancellation?.Cancel();
            CancelTopomapRequest(slot);
            slot.Binding?.DetachRun();
            slot.ClearComputedWindowRange();
            slot.IsStale = true;
        }
    }

    private void AdvanceLinkedCursorWindows()
    {
        if (!IsCrossPanelLinkingEnabled || isDisposing || IsPlaying || isTimelineDragging ||
            LinkCoordinator.IsProgrammaticSyncActive || Preprocessing.AreScientificInputsBlocked) return;
        _ = AdvanceSessionAsync();
        var states = LinkCoordinator.SnapshotAllStates();
        foreach (var group in states.Values.Where(s => s.FollowsTime).GroupBy(s => s.SourcePanelId))
        {
            if (!LinkCoordinator.IsMovingSource(group.Key) ||
                LinkCoordinator.GetTargetState(group.Key) is not { LockedWindow: { } window } root ||
                GetOpenSlot(group.Key) is not { IsClosed: false } slot) continue;
            var moved = window.MoveToCursor(PositionSeconds, DurationSeconds);
            if (moved == window)
            {
                if (LinkDispatch.IsMoving(group.Key)) continue;
                if (CanFreezeDisplayedResult(slot))
                {
                    // A result may have arrived while playing or dragging.
                    if (group.Any(s => s.LockedWindow?.StartSample != window.StartSample ||
                                       s.LockedWindow?.EndSample != window.EndSample ||
                                       (GetOpenSlot(s.TargetPanelId) is { SupportsWindowCursorControl: true,
                                            HasComputedWindowRange: false, RequestedRange: null } target &&
                                        !HasPendingWindowRequest(target.AlgorithmId))))
                        _ = NotifyLinkSourceChangedAsync(group.Key);
                    continue;
                }
            }
            _ = MoveLinkedSourceAsync(slot, root, moved);
        }
    }

    private async Task MoveLinkedSourceAsync(ReviewAnalysisCardViewModel slot,
        ReviewTargetLinkState root, ReviewLinkedWindow moved)
    {
        var source = root.SourcePanelId;
        var generation = LinkDispatch.Begin(source, moving: true);
        try
        {
            var fields = LinkFieldScope.TimeWindow;
            if (root.HasLockedBand) fields |= LinkFieldScope.FrequencyBand;
            if (root.HasLockedChannel) fields |= LinkFieldScope.FocusChannel;
            var snapshot = CaptureLinkSnapshot(source, moved, root.LockedBand);
            // Ignore intermediate binding/topomap notifications. Dispatch only
            // the accepted, actually displayed range of the newest request.
            if (!await ApplySourcePanelOverrideAsync(snapshot, fields) ||
                !LinkDispatch.IsCurrent(source, generation) || slot.IsClosed) return;
            LinkDispatch.EndMotion(source, generation);
            await NotifyLinkSourceChangedAsync(source);
        }
        catch (OperationCanceledException) { }
        catch (Exception error)
        {
            if (!isDisposing && !slot.IsClosed && LinkDispatch.IsCurrent(source, generation))
                slot.AnalysisPreparationText = $"联动窗口计算失败：{error.Message}";
        }
        finally
        {
            LinkDispatch.EndMotion(source, generation);
        }
    }
}
