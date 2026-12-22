namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal void ResetAllAnalysisLinks()
    {
        ++syncGeneration;
        activeSyncLayout = null;
        linkedResults.Clear();
        LinkCoordinator.ResetSession();
        if (RbpAnalysis.IsWindowLocked)
            RbpAnalysis.UnlockWindow();
        linkedDurationRestoreValues.Clear();
        RefreshAllSlotLinkBanners();
    }

    internal async Task ResetAllAnalysisLinksAsync()
    {
        ++syncGeneration;
        activeSyncLayout = null;
        linkedResults.Clear();
        var slotsToRestore = OpenAnalysisSlots
            .Where(slot => !slot.IsClosed &&
                (LinkCoordinator.GetTargetState(slot.SourceAlgorithmId) is not null ||
                 (slot.SourceAlgorithmId == "rbp" && RbpAnalysis.IsWindowLocked) ||
                 slot.UnlockedPsdRunRequest is not null ||
                 slot.UnlockedStftRunRequest is not null ||
                 slot.UnlockedRbpRunRequest is not null))
            .ToArray();

        LinkCoordinator.ResetSession();
        foreach (var slot in slotsToRestore)
            await RefreshUnlinkedTargetAsync(slot);

        if (RbpAnalysis.IsWindowLocked)
            RbpAnalysis.UnlockWindow();
        foreach (var targetPanelId in linkedDurationRestoreValues.Keys.ToArray())
            RestoreLinkedDurationOption(targetPanelId);
        RefreshAllSlotLinkBanners();
    }
}
