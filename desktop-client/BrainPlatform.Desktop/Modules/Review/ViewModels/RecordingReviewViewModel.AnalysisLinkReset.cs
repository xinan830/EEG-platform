using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal void ResetAllAnalysisLinks()
    {
        ++syncGeneration;
        PublishSession(null);
        detachedSpectra.Clear();
        activeSyncLayout = null;
        LinkCoordinator.ResetSession();
        if (RbpAnalysis.IsWindowLocked)
            RbpAnalysis.UnlockWindow();
        linkedDurationRestoreValues.Clear();
        RefreshAllSlotLinkBanners();
    }

    internal async Task ResetAllAnalysisLinksAsync(IReadOnlySet<string>? restoringPanels = null)
    {
        ++syncGeneration;
        activeSyncLayout = null;
        PublishSession(null);
        var slotsToRestore = OpenAnalysisSlots
            .Where(slot => !slot.IsClosed &&
                (LinkCoordinator.GetTargetState(slot.AlgorithmId) is not null ||
                 (slot.AlgorithmId == "rbp" && RbpAnalysis.IsWindowLocked) ||
                 slot.UnlockedPsdRunRequest is not null ||
                 slot.UnlockedStftRunRequest is not null ||
                 slot.UnlockedRbpRunRequest is not null))
            .ToArray();

        LinkCoordinator.ResetSession();
        await Task.WhenAll(slotsToRestore.Select(RestoreAsync));

        async Task RestoreAsync(ReviewAnalysisCardViewModel slot)
        {
            if (slot.SupportsWindowCursorControl && restoringPanels?.Contains(slot.AlgorithmId) == true)
            {
                // The layout will request its final inputs. Avoid an intermediate
                // independent solve with the previous selection.
                TryCancelStandaloneRequest(slot);
                slot.ClearComputedWindowRange();
                slot.IsStale = true;
                using (LinkCoordinator.BeginProgrammaticSync()) RestoreLinkedDurationOption(slot.AlgorithmId);
                return;
            }
            await RefreshUnlinkedTargetAsync(slot);
        }

        if (RbpAnalysis.IsWindowLocked)
            RbpAnalysis.UnlockWindow();
        foreach (var targetPanelId in linkedDurationRestoreValues.Keys.ToArray())
            RestoreLinkedDurationOption(targetPanelId);
        RefreshAllSlotLinkBanners();
    }
}
