using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal ReviewCurrentSettingsContext CaptureCurrentSettingsContext(ReviewAnalysisCardViewModel slot)
    {
        var selection = montageSelection.Capture();
        var selectedMontage = selection.SelectedMontage;
        var resolvedMontage = analysisRecording is not null
            ? ResolveAnalysisMontage(analysisRecording, selection)
            : null;
        var montageId = resolvedMontage?.Id ?? selectedMontage?.Id ?? string.Empty;
        var refLabel = CurrentAnalysisMontageDisplayText;
        if (IsTemporaryWaveformMontageActive)
            refLabel = $"{refLabel}（波形临时显示，不影响分析）";
        var montageNames = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (var profile in montageSelection.AvailableMontages)
        {
            if (!string.IsNullOrWhiteSpace(profile.Id) && !string.IsNullOrWhiteSpace(profile.DisplayName))
                montageNames[profile.Id] = profile.DisplayName;
        }
        if (analysisRecording?.MontageCatalogue is { } catalogue)
        {
            foreach (var desc in catalogue)
            {
                if (string.IsNullOrWhiteSpace(desc.Id)) continue;
                var display = !string.IsNullOrWhiteSpace(desc.SourceProfileId) &&
                              montageNames.TryGetValue(desc.SourceProfileId, out var matched)
                    ? matched
                    : desc.Label;
                if (!string.IsNullOrWhiteSpace(display))
                    montageNames[desc.Id] = display;
            }
        }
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
            LinkStatusLabel: linkLabel,
            MontageDisplayNames: montageNames);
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
