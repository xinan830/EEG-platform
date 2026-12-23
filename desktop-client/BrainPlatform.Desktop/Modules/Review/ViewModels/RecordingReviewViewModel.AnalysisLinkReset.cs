namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal void ResetAllAnalysisLinks()
    {
        ++syncGeneration;
        activeSyncLayout = null;
        deferredLinkResults.Clear();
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
        var slotsToRestore = OpenAnalysisSlots
            .Where(slot => !slot.IsClosed &&
                (LinkCoordinator.GetTargetState(slot.AlgorithmId) is not null ||
                 (slot.AlgorithmId == "rbp" && RbpAnalysis.IsWindowLocked) ||
                 slot.UnlockedPsdRunRequest is not null ||
                 slot.UnlockedStftRunRequest is not null ||
                 slot.UnlockedRbpRunRequest is not null))
            .ToArray();

        deferredLinkResults.Clear();
        LinkCoordinator.ResetSession();
        foreach (var slot in slotsToRestore)
        {
            if (slot.SupportsWindowCursorControl && restoringPanels?.Contains(slot.AlgorithmId) == true)
            {
                // The layout will request its final inputs. Avoid an intermediate
                // independent solve with the previous selection.
                TryCancelStandaloneRequest(slot);
                slot.ClearComputedWindowRange();
                slot.IsStale = true;
                using (LinkCoordinator.BeginProgrammaticSync()) RestoreLinkedDurationOption(slot.AlgorithmId);
                continue;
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
