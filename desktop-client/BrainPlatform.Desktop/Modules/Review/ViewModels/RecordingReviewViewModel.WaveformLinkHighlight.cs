using System.Globalization;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    private ReviewWaveformLinkHighlight? activeLinkedWindowHighlight;

    public ReviewWaveformLinkHighlight? ActiveLinkedWindowHighlight
    {
        get => activeLinkedWindowHighlight;
        private set => SetProperty(ref activeLinkedWindowHighlight, value);
    }

    internal void RefreshWaveformLinkHighlight()
    {
        if (!IsCrossPanelLinkingEnabled)
        {
            ActiveLinkedWindowHighlight = null;
            return;
        }

        var active = LinkCoordinator.SnapshotAllStates().Values
            .Where(s => s.IsLinked &&
                        s.LockedWindow is { IsValid: true } &&
                        GetOpenSlot(s.TargetPanelId) is { IsClosed: false })
            .OrderByDescending(s => s.AppliedRevision)
            .ThenByDescending(s => s.ApplyMode == LinkApplyMode.FollowSource)
            .FirstOrDefault();

        if (active?.LockedWindow is not { IsValid: true } win)
        {
            ActiveLinkedWindowHighlight = null;
            return;
        }

        var isFollowing = active.SourcePanelId == SessionOwner ? Session?.Follow == true : active.ApplyMode == LinkApplyMode.FollowSource &&
                          !active.FrozenBySourceClose &&
                          active.FollowScope.HasFlag(LinkFieldScope.TimeWindow);

        var label = string.Create(
            CultureInfo.InvariantCulture,
            $"{(isFollowing ? "联动跟随" : "联动区间")} {win.StartSeconds:F1}–{win.EndSeconds:F1} s ({win.DurationSeconds:F1}s)");
        var tooltip = string.Create(
            CultureInfo.InvariantCulture,
            $"{active.SourcePanelTitle} 联动计算区间：{win.StartSeconds:F2}–{win.EndSeconds:F2} s（时长 {win.DurationSeconds:F1} s）");

        ActiveLinkedWindowHighlight = new ReviewWaveformLinkHighlight(
            win.StartSeconds, win.EndSeconds, label, tooltip, isFollowing);
    }

    internal Task SeekWaveformForLinkAsync(double positionSeconds)
    {
        var target = Math.Clamp(positionSeconds, 0.0, Math.Max(0.0, DurationSeconds));
        var wasPlaying = playback.IsPlaying;
        var wasCompleted = playback.IsCompleted;
        playback.SeekSeconds(target);
        UpdateViewportStart(GetFollowViewportStart(playback.PositionSeconds));
        RaisePropertyChanged(nameof(PositionSeconds));
        RaisePropertyChanged(nameof(PositionTimeText));
        PublishPlaybackChanges(wasPlaying, wasCompleted);

        // Update visual cursor indicators without dispatching ReviewCursorDispatchEvent.Selected,
        // so jumping to the linked range end never overwrites the freshly confirmed link.
        foreach (var slot in OpenAnalysisSlots)
        {
            if (slot.SupportsWindowCursorControl)
            {
                UpdateIntervalStateChartCursor(slot, playback.PositionSeconds);
                slot.UpdateCursorExpiration(playback.PositionSeconds, IsPlaying);
            }
            else if (slot.AlgorithmId == SleepStagingPanelId)
            {
                UpdateSleepStagingCursor(playback.PositionSeconds);
            }
        }

        return session.LoadViewportAsync(ViewportStartSeconds, playback.PositionSeconds);
    }
}
