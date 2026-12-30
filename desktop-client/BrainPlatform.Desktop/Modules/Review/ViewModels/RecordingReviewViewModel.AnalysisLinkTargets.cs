using System.Globalization;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    private readonly Dictionary<string, double> linkedDurationRestoreValues = new(StringComparer.Ordinal);
    private async Task ApplyLinkStateToTargetSlotAsync(
        ReviewAnalysisLinkSnapshot snapshot,
        ReviewLinkTargetPreview preview,
        ReviewTargetLinkState state)
    {
        var targetId = preview.TargetPanelId;
        var slot = GetOpenSlot(targetId);
        var opening = slot is null;
        if (opening && IsStandalonePanelId(targetId))
        {
            // Apply the linked band/channel before the first solver request.
            if (analysisCoordinators.Count == 0) throw new InvalidOperationException("回放页未配置后端分析协调器。");
            slot = ShowNewAnalysisSlot(targetId);
        }
        else if (opening)
        {
            // PrepareSlotAsync already applies the current link to PSD, RBP and STFT.
            await OpenAnalysisAsync(targetId);
            slot = GetOpenSlot(targetId);
        }
        if (slot is null || slot.IsClosed || LinkCoordinator.GetTargetState(targetId) != state) return;

        if (!opening) slot.ClearDispatchFailure();
        // A preview can remain open while the target is edited or recomputed.
        var reuse = !opening && preview.Decision == LinkTargetDecision.ReuseResult &&
            slot.AppliedResultDigest == preview.TargetInputDigest && CanFreezeDisplayedResult(slot);
        var recompute = !reuse && (preview.Decision != LinkTargetDecision.UpdateDisplayOnly ||
            !CanFreezeDisplayedResult(slot));

        // Only synchronous property writes are programmatic. Awaiting a solver inside
        // this scope would also suppress unrelated user input on every other panel.
        using (LinkCoordinator.BeginProgrammaticSync())
        {
            slot.RefreshLinkState(state);
            SyncLinkedDurationOption(targetId, preview.EffectiveWindow);
            ApplyLinkedParameters(preview);
        }

        if (targetId == "psd")
        {
            if (!opening && !reuse && (preview.EffectiveWindow is not null || slot.UnlockedPsdRunRequest is not null))
                await RebindLinkedRunAsync(slot);
            else
            {
                PsdAnalysis.RefreshDisplayedSpectrum();
                if (PsdAnalysis.IsTopomapSelected) await RefreshPsdTopomapAsync(slot);
            }
        }
        else if (targetId == "rbp")
        {
            if (preview.EffectiveFocusChannel is { } focus &&
                slot.ActiveRunRequest?.Config.TryGetProperty("channel", out var input) == true &&
                !string.Equals(input.GetString(), focus, StringComparison.OrdinalIgnoreCase))
                slot.IsStale = true;
            if (slot.IsStale || (!opening && !reuse && (preview.EffectiveWindow is not null || slot.UnlockedRbpRunRequest is not null)))
                await RebindLinkedRunAsync(slot);
        }
        else if (targetId == "stft")
        {
            if (!opening && !reuse && (preview.EffectiveWindow is not null ||
                preview.EffectiveFocusChannel is not null || slot.UnlockedStftRunRequest is not null))
                await RebindLinkedRunAsync(slot);
        }
        else if (recompute)
        {
            await RefreshWindowedSlotForCursorAsync(slot);
        }
        else if (targetId == SourceLocalizationPanelId && reuse)
        {
            SourceLocalizationAnalysis.MarkCurrent("已沿用当前源定位结果（输入一致）");
        }

        // The binding publishes the window before its selected topomap has finished loading.
        if ((targetId == "rbp" && RbpAnalysis.IsTopomapSelected) ||
            (targetId == "psd" && PsdAnalysis.IsTopomapSelected))
            await slot.PendingTopomap;
        if (LinkCoordinator.GetTargetState(targetId) != state || slot.IsClosed) return;
        if (CanFreezeDisplayedResult(slot))
            slot.AppliedResultDigest = preview.TargetInputDigest;
        else if (!slot.DispatchFailed && !slot.SupportsWindowCursorControl && state.HasLockedTime && !slot.IsAnalysisLoading)
            slot.ReportDispatchFailure(SourceFailureMessage(targetId));
    }

    private void ApplyLinkedParameters(ReviewLinkTargetPreview preview)
    {
        var channel = preview.EffectiveFocusChannel;
        var band = preview.EffectiveBand;
        if (band is { BandId: "custom", LowHz: double low, HighHz: double high } && preview.TargetPanelId is "psd" or "rbp")
            (preview.TargetPanelId == "psd" ? PsdAnalysis.CustomBand : RbpAnalysis.CustomBand).Restore(low, high);
        switch (preview.TargetPanelId)
        {
            case "psd":
                if (!string.IsNullOrWhiteSpace(channel)) PsdAnalysis.SelectedChannel = channel;
                if (band?.BandId is { } psdBand) PsdAnalysis.SelectedTopomapBandId = psdBand;
                break;
            case "rbp":
                if (!string.IsNullOrWhiteSpace(channel)) RbpParameters.Channel = channel;
                if (band?.BandId is { } rbpBand) RbpAnalysis.SelectedTopomapBandId = rbpBand;
                break;
            case SpecparamPanelId when !string.IsNullOrWhiteSpace(channel):
                SpecparamAnalysis.SelectedChannel = channel;
                break;
            case EntropyPanelId when !string.IsNullOrWhiteSpace(channel):
                EntropyAnalysis.SelectedChannel = channel;
                break;
            case PacPanelId when !string.IsNullOrWhiteSpace(channel):
                PacAnalysis.SelectedChannel = channel;
                break;
            case SourceLocalizationPanelId when band is { HasExplicitBounds: true }:
                SourceLocalizationAnalysis.SelectedBandId = band.BandId ?? "custom";
                if (SourceLocalizationAnalysis.IsCustomBandSelected)
                {
                    SourceLocalizationAnalysis.CustomLowHzText = band.LowHz!.Value.ToString("R", CultureInfo.InvariantCulture);
                    SourceLocalizationAnalysis.CustomHighHzText = band.HighHz!.Value.ToString("R", CultureInfo.InvariantCulture);
                }
                break;
            default:
                if (band?.BandId is { } id) SetWindowPanelBand(preview.TargetPanelId, id);
                break;
        }
    }

    private void SetWindowPanelBand(string panel, string band)
    {
        switch (panel)
        {
            case ConnectivityPanelId: ConnectivityAnalysis.SelectedBand = band; break;
            case DynamicConnectivityPanelId: DynamicConnectivityAnalysis.SelectedBand = band; break;
            case EnvelopeCapPanelId: EnvelopeCapAnalysis.SelectedBand = band; break;
            case GaussianHmmPanelId: GaussianHmmAnalysis.SelectedBand = band; break;
            case SourceLocalizationPanelId: SourceLocalizationAnalysis.SelectedBandId = band; break;
            case MicrostatesPanelId when band is "2-20" or "1-40": MicrostatesAnalysis.SelectedBandpass = band; break;
        }
    }

    internal static bool TryMatchPresetDuration(IEnumerable<double> presetSeconds, double durationSeconds, out double matched)
    {
        matched = 0.0d;
        if (!double.IsFinite(durationSeconds) || durationSeconds <= 0.0d) return false;
        foreach (var opt in presetSeconds)
        {
            if (opt > 0.0d && Math.Abs(opt - durationSeconds) <= 0.05d)
            {
                matched = opt;
                return true;
            }
        }
        return false;
    }

    private void SyncLinkedDurationOption(string targetPanelId, ReviewLinkedWindow? window)
    {
        if (window is not { } w || !TryGetLinkedDurationOption(targetPanelId, out var current)) return;
        if (!TryMatchPanelDuration(targetPanelId, w.DurationSeconds, out var matched)) return;
        linkedDurationRestoreValues.TryAdd(targetPanelId, current);
        SetLinkedDurationOption(targetPanelId, matched);
    }

    internal void RestoreLinkedDurationOption(string targetPanelId)
    {
        if (!linkedDurationRestoreValues.Remove(targetPanelId, out var original)) return;
        SetLinkedDurationOption(targetPanelId, original);
    }

    private bool TryMatchPanelDuration(string targetPanelId, double durationSeconds, out double matched) =>
        targetPanelId switch
        {
            "source_localization" => TryMatchPresetDuration(SourceLocalizationAnalysis.IntervalOptions.Select(o => o.Value), durationSeconds, out matched),
            "connectivity" => TryMatchPresetDuration(ConnectivityAnalysis.WindowDurationOptions.Select(o => o.Seconds), durationSeconds, out matched),
            "specparam" => TryMatchPresetDuration(SpecparamAnalysis.WindowDurationOptions.Select(o => o.Id), durationSeconds, out matched),
            "entropy" => TryMatchPresetDuration(EntropyAnalysis.WindowDurationOptions.Select(o => o.Seconds), durationSeconds, out matched),
            "microstates" => TryMatchPresetDuration(MicrostatesAnalysis.WindowDurationOptions.Select(o => o.Id), durationSeconds, out matched),
            "pac" => TryMatchPresetDuration(PacAnalysis.WindowDurationOptions.Select(o => o.Seconds), durationSeconds, out matched),
            "dynamic_connectivity" => TryMatchPresetDuration(DynamicConnectivityAnalysis.IntervalOptions.Select(o => o.Value), durationSeconds, out matched),
            "envelope_cap" => TryMatchPresetDuration(EnvelopeCapAnalysis.IntervalOptions.Select(o => o.Value), durationSeconds, out matched),
            "gaussian_hmm" => TryMatchPresetDuration(GaussianHmmAnalysis.IntervalOptions.Select(o => o.Value), durationSeconds, out matched),
            _ => (matched = 0.0d) > 0.0d,
        };

    private bool TryGetLinkedDurationOption(string targetPanelId, out double duration) =>
        targetPanelId switch
        {
            "source_localization" => (duration = SourceLocalizationAnalysis.SelectedIntervalSeconds) > 0.0d,
            "connectivity" => (duration = ConnectivityAnalysis.SelectedWindowSeconds) > 0.0d,
            "specparam" => (duration = SpecparamAnalysis.SelectedWindowSeconds) > 0.0d,
            "entropy" => (duration = EntropyAnalysis.SelectedWindowSeconds) > 0.0d,
            "microstates" => (duration = MicrostatesAnalysis.SelectedWindowSeconds) > 0.0d,
            "pac" => (duration = PacAnalysis.SelectedWindowSeconds) > 0.0d,
            "dynamic_connectivity" => (duration = DynamicConnectivityAnalysis.SelectedIntervalSeconds) > 0.0d,
            "envelope_cap" => (duration = EnvelopeCapAnalysis.SelectedIntervalSeconds) > 0.0d,
            "gaussian_hmm" => (duration = GaussianHmmAnalysis.SelectedIntervalSeconds) > 0.0d,
            _ => (duration = 0.0d) > 0.0d,
        };

    private void SetLinkedDurationOption(string targetPanelId, double duration)
    {
        switch (targetPanelId)
        {
            case "source_localization": SourceLocalizationAnalysis.SelectedIntervalSeconds = duration; break;
            case "connectivity": ConnectivityAnalysis.SelectedWindowSeconds = duration; break;
            case "specparam": SpecparamAnalysis.SelectedWindowSeconds = duration; break;
            case "entropy": EntropyAnalysis.SelectedWindowSeconds = duration; break;
            case "microstates": MicrostatesAnalysis.SelectedWindowSeconds = duration; break;
            case "pac": PacAnalysis.SelectedWindowSeconds = duration; break;
            case "dynamic_connectivity": DynamicConnectivityAnalysis.SelectedIntervalSeconds = duration; break;
            case "envelope_cap": EnvelopeCapAnalysis.SelectedIntervalSeconds = duration; break;
            case "gaussian_hmm": GaussianHmmAnalysis.SelectedIntervalSeconds = duration; break;
        }
    }

    private Task RefreshUnlinkedTargetAsync(ReviewAnalysisCardViewModel slot)
    {
        using (LinkCoordinator.BeginProgrammaticSync()) RestoreLinkedDurationOption(slot.AlgorithmId);
        return slot.SupportsWindowCursorControl
            ? RefreshWindowedSlotForCursorAsync(slot) : RebindLinkedRunAsync(slot);
    }
}
