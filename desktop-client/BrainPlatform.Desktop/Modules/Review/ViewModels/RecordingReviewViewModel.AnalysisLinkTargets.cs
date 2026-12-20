using System.Globalization;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    private async Task ApplyLinkStateToTargetSlotAsync(
        ReviewAnalysisLinkSnapshot snapshot,
        ReviewLinkTargetPreview preview,
        ReviewTargetLinkState state)
    {
        var targetId = preview.TargetPanelId;
        var slot = GetOpenSlot(targetId);
        if (slot is null)
        {
            await OpenAnalysisAsync(targetId);
            slot = GetOpenSlot(targetId);
        }
        if (slot is null || slot.IsClosed || LinkCoordinator.GetTargetState(targetId) != state) return;

        using var _ = LinkCoordinator.BeginProgrammaticSync();
        slot.RefreshLinkState(state);

        if (preview.Decision == LinkTargetDecision.ReuseResult)
        {
            if (targetId == "source_localization" && SourceLocalizationAnalysis.HasData)
                SourceLocalizationAnalysis.MarkCurrent("已沿用当前源定位结果（输入一致）");
            return;
        }

        switch (targetId)
        {
            case "source_localization":
                await ApplyToSourceLocalizationAsync(slot, preview);
                break;
            case "psd":
                await ApplyToPsdAsync(slot, preview);
                break;
            case "rbp":
                await ApplyToRbpAsync(slot, preview);
                break;
            case "stft":
                if (!string.IsNullOrWhiteSpace(preview.EffectiveFocusChannel))
                    StftParameters.Channel = preview.EffectiveFocusChannel;
                if (preview.EffectiveWindow is { } stftWin)
                    await RequestSlotWindowIfBoundAsync(slot, stftWin.StartSeconds);
                break;
            case "specparam":
                if (!string.IsNullOrWhiteSpace(preview.EffectiveFocusChannel))
                    SpecparamAnalysis.SelectedChannel = preview.EffectiveFocusChannel;
                if (preview.Decision == LinkTargetDecision.RecomputeRequired)
                    await RefreshSpecparamSlotAsync(slot, debounce: false, forceRefresh: true);
                break;
            case "connectivity":
                if (preview.EffectiveBand?.BandId is { } cBand)
                    ConnectivityAnalysis.SelectedBand = cBand;
                await RefreshConnectivitySlotAsync(slot, debounce: false);
                break;
            case "dynamic_connectivity":
                if (preview.EffectiveBand?.BandId is { } dcBand)
                    DynamicConnectivityAnalysis.SelectedBand = dcBand;
                await RefreshDynamicConnectivitySlotAsync(slot, debounce: false, forceRefresh: true);
                break;
            case "envelope_cap":
                if (preview.EffectiveBand?.BandId is { } capBand)
                    EnvelopeCapAnalysis.SelectedBand = capBand;
                await RefreshEnvelopeCapSlotAsync(slot, debounce: false, forceRefresh: true);
                break;
            case "gaussian_hmm":
                if (preview.EffectiveBand?.BandId is { } hmmBand)
                    GaussianHmmAnalysis.SelectedBand = hmmBand;
                await RefreshGaussianHmmSlotAsync(slot, debounce: false, forceRefresh: true);
                break;
            case "entropy":
                if (!string.IsNullOrWhiteSpace(preview.EffectiveFocusChannel))
                    EntropyAnalysis.SelectedChannel = preview.EffectiveFocusChannel;
                if (preview.Decision == LinkTargetDecision.RecomputeRequired)
                    await RefreshEntropySlotAsync(slot, debounce: false, forceRefresh: true);
                break;
            case "microstates":
                if (preview.EffectiveBand?.BandId is ("2-20" or "1-40"))
                    MicrostatesAnalysis.SelectedBandpass = preview.EffectiveBand.BandId;
                await RefreshMicrostatesSlotAsync(slot, debounce: false);
                break;
            case "pac":
                if (!string.IsNullOrWhiteSpace(preview.EffectiveFocusChannel))
                    PacAnalysis.SelectedChannel = preview.EffectiveFocusChannel;
                await RefreshPacSlotAsync(slot, debounce: false, forceRefresh: true);
                break;
        }
    }

    private async Task ApplyToSourceLocalizationAsync(ReviewAnalysisCardViewModel slot, ReviewLinkTargetPreview preview)
    {
        if (preview.EffectiveBand is { HasExplicitBounds: true } band)
        {
            var bandId = band.BandId ?? "custom";
            SourceLocalizationAnalysis.SelectedBandId = bandId;
            if (string.Equals(bandId, "custom", StringComparison.Ordinal))
            {
                SourceLocalizationAnalysis.CustomLowHzText = band.LowHz!.Value.ToString("R", CultureInfo.InvariantCulture);
                SourceLocalizationAnalysis.CustomHighHzText = band.HighHz!.Value.ToString("R", CultureInfo.InvariantCulture);
            }
        }
        if (preview.Decision == LinkTargetDecision.RecomputeRequired)
            await RefreshSourceLocalizationSlotAsync(slot, debounce: false, forceRefresh: false);
    }

    private async Task ApplyToPsdAsync(ReviewAnalysisCardViewModel slot, ReviewLinkTargetPreview preview)
    {
        if (!string.IsNullOrWhiteSpace(preview.EffectiveFocusChannel))
            PsdAnalysis.SelectedChannel = preview.EffectiveFocusChannel;
        if (preview.EffectiveBand?.BandId is { } bandId)
            PsdAnalysis.SelectedTopomapBandId = bandId;
        if (preview.EffectiveWindow is { } win)
        {
            PsdAnalysis.SelectedScope = PsdReviewAnalysisViewModel.ScopeWindow;
            await RequestSlotWindowIfBoundAsync(slot, win.StartSeconds);
        }
    }

    private async Task ApplyToRbpAsync(ReviewAnalysisCardViewModel slot, ReviewLinkTargetPreview preview)
    {
        if (!string.IsNullOrWhiteSpace(preview.EffectiveFocusChannel))
            RbpParameters.Channel = preview.EffectiveFocusChannel;
        if (preview.EffectiveBand?.BandId is { } bandId)
            RbpAnalysis.SelectedTopomapBandId = bandId;
        if (preview.EffectiveWindow is { } win)
            await RequestSlotWindowIfBoundAsync(slot, win.StartSeconds);
    }

    private static Task RequestSlotWindowIfBoundAsync(ReviewAnalysisCardViewModel slot, double startSeconds) =>
        slot.Binding is not null ? slot.Binding.LoadAtSecondsAsync(startSeconds) : Task.CompletedTask;

    private Task RefreshUnlinkedTargetAsync(ReviewAnalysisCardViewModel slot) => slot.SourceAlgorithmId switch
    {
        "source_localization" => RefreshSourceLocalizationSlotAsync(slot, debounce: false),
        "specparam" => RefreshSpecparamSlotAsync(slot, debounce: false),
        "connectivity" => RefreshConnectivitySlotAsync(slot, debounce: false),
        "dynamic_connectivity" => RefreshDynamicConnectivitySlotAsync(slot, debounce: false),
        "envelope_cap" => RefreshEnvelopeCapSlotAsync(slot, debounce: false),
        "gaussian_hmm" => RefreshGaussianHmmSlotAsync(slot, debounce: false),
        "entropy" => RefreshEntropySlotAsync(slot, debounce: false),
        "microstates" => RefreshMicrostatesSlotAsync(slot, debounce: false),
        "pac" => RefreshPacSlotAsync(slot, debounce: false),
        _ => Task.CompletedTask,
    };
}
