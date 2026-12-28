using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal ReviewCurrentSettingsContext CaptureCurrentSettingsContext(ReviewAnalysisCardViewModel slot)
    {
        var selectedMontage = montageSelection.Capture().SelectedMontage;
        var montageId = selectedMontage?.Id ?? string.Empty;
        var refLabel = selectedMontage?.DisplayName ?? AcquisitionMontage?.DisplayName ?? "原始采集导联";
        var badPolicy = Preprocessing?.BadChannelPolicy ?? "none";
        var badChannels = Preprocessing?.SelectedBadChannels ?? [];
        var artPolicy = Preprocessing?.ArtifactPolicy ?? "none";
        var remMethod = Preprocessing?.RemovalMethod ?? "none";
        var icaExcluded = Preprocessing?.ConfirmedIcaExcluded ?? [];
        var prepEnabled = (badPolicy != "none" && badChannels.Count > 0) || artPolicy != "none" || remMethod != "none";

        var cursorModeLabel = !slot.IsTimeWindowEditable
            ? "联动锁定"
            : slot.SupportsWindowCursorControl
                ? (slot.FollowCursor ? "跟随游标" : "手动按窗")
                : "全段查表";

        var linkLabel = slot.HasLinkBanner ? "持续联动" : "未联动";

        return new ReviewCurrentSettingsContext(
            MontageId: montageId,
            ReferenceLabel: refLabel,
            PreprocessingEnabled: prepEnabled,
            BadChannelPolicy: badPolicy,
            BadChannels: badChannels,
            ArtifactRejectionPolicy: artPolicy,
            ArtifactRemovalMethod: remMethod,
            ConfirmedIcaExcluded: icaExcluded,
            FilterLowHz: null,
            FilterHighHz: null,
            NotchHz: null,
            CursorModeLabel: cursorModeLabel,
            LinkStatusLabel: linkLabel);
    }

    internal void RefreshAllOpenPanelInspections()
    {
        foreach (var slot in OpenAnalysisSlots)
        {
            if (!slot.IsClosed)
                slot.RefreshInspectionDiff();
        }
    }
}
