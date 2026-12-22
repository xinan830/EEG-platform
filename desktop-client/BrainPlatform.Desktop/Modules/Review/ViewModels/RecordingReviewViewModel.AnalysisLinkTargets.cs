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
        if (slot is null)
        {
            await OpenAnalysisAsync(targetId);
            slot = GetOpenSlot(targetId);
        }
        if (slot is null || slot.IsClosed || LinkCoordinator.GetTargetState(targetId) != state) return;

        using var _ = LinkCoordinator.BeginProgrammaticSync();
        slot.RefreshLinkState(state);
        SyncLinkedDurationOption(targetId, preview.EffectiveWindow);

        if (preview.Decision == LinkTargetDecision.ReuseResult && targetId == "psd")
        {
            if (!string.IsNullOrWhiteSpace(preview.EffectiveFocusChannel))
                PsdAnalysis.SelectedChannel = preview.EffectiveFocusChannel;
            if (preview.EffectiveBand?.BandId is { } displayBandId)
                PsdAnalysis.SelectedTopomapBandId = displayBandId;
            PsdAnalysis.RefreshDisplayedSpectrum();
            if (PsdAnalysis.IsTopomapSelected) await RefreshPsdTopomapAsync(slot);
            return;
        }

        if (preview.Decision == LinkTargetDecision.ReuseResult && targetId != "rbp")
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
                await ApplyToStftAsync(slot, preview);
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
            var source = slot.UnlockedPsdRunRequest ?? slot.ActiveRunRequest ??
                slot.Coordinator.CurrentSnapshot?.ToRunRequest();
            if (source is null)
                throw new InvalidOperationException("当前 PSD 缺少可恢复的科学配置快照，无法安全锁定联动区间。");
            slot.UnlockedPsdRunRequest ??= source;
            slot.UnlockedPsdScope ??= PsdAnalysis.SelectedScope;
            PsdAnalysis.SelectedScope = PsdReviewAnalysisViewModel.ScopeWindow;
            var linked = ReviewExactLinkedWindowRequest.Create(source, "psd", win.StartSeconds, win.EndSeconds);
            await DetachSlotAsync(slot);
            await AttachOnDemandSlotAsync(slot, linked, analysisLifetime.Token, win.EndSeconds);
            return;
        }

        PsdAnalysis.RefreshDisplayedSpectrum();
        if (PsdAnalysis.IsTopomapSelected) await RefreshPsdTopomapAsync(slot);
    }

    private async Task ApplyToStftAsync(ReviewAnalysisCardViewModel slot, ReviewLinkTargetPreview preview)
    {
        if (preview.EffectiveWindow is null && string.IsNullOrWhiteSpace(preview.EffectiveFocusChannel)) return;
        var source = slot.UnlockedStftRunRequest ?? slot.ActiveRunRequest ??
            slot.Coordinator.CurrentSnapshot?.ToRunRequest();
        if (source is null)
            throw new InvalidOperationException("当前 STFT 缺少可恢复的科学配置快照，无法安全应用通道或时间联动。");
        slot.UnlockedStftRunRequest ??= source;

        if (preview.EffectiveWindow is { } window)
        {
            var linked = ReviewExactLinkedWindowRequest.Create(source, "stft", window.StartSeconds,
                window.EndSeconds, preview.EffectiveFocusChannel);
            await DetachSlotAsync(slot);
            await AttachOnDemandSlotAsync(slot, linked, analysisLifetime.Token, window.EndSeconds);
            return;
        }

        if (!string.IsNullOrWhiteSpace(preview.EffectiveFocusChannel))
        {
            var linked = ReviewExactLinkedWindowRequest.WithStftChannel(source, preview.EffectiveFocusChannel);
            await DetachSlotAsync(slot);
            await AttachOnDemandSlotAsync(slot, linked, analysisLifetime.Token, PositionSeconds);
        }
    }

    private async Task RestorePsdDynamicWindowAsync(ReviewAnalysisCardViewModel slot)
    {
        var remaining = LinkCoordinator.GetTargetState(slot.SourceAlgorithmId);
        var request = slot.UnlockedPsdRunRequest;
        if (remaining?.LockedWindow is { } lockedWindow)
        {
            var source = request ?? slot.ActiveRunRequest ?? slot.Coordinator.CurrentSnapshot?.ToRunRequest();
            if (source is null)
                throw new InvalidOperationException("当前 PSD 缺少科学配置快照，无法保留剩余的锁定时间窗。");
            slot.UnlockedPsdRunRequest ??= source;
            slot.UnlockedPsdScope ??= PsdAnalysis.SelectedScope;
            PsdAnalysis.SelectedScope = PsdReviewAnalysisViewModel.ScopeWindow;
            var linked = ReviewExactLinkedWindowRequest.Create(source, "psd", lockedWindow.StartSeconds, lockedWindow.EndSeconds);
            await DetachSlotAsync(slot);
            await AttachOnDemandSlotAsync(slot, linked, analysisLifetime.Token, lockedWindow.EndSeconds);
            return;
        }

        slot.UnlockedPsdRunRequest = null;
        if (request is null)
        {
            if (slot.Binding is not null) await slot.Binding.LoadAtSecondsAsync(PositionSeconds);
            return;
        }
        PsdAnalysis.SelectedScope = slot.UnlockedPsdScope ?? PsdReviewAnalysisViewModel.ScopeSummary;
        slot.UnlockedPsdScope = null;
        await DetachSlotAsync(slot);
        await AttachFullRunSlotAsync(slot, request, analysisLifetime.Token);
    }

    private async Task RestoreStftDynamicWindowAsync(ReviewAnalysisCardViewModel slot)
    {
        var request = slot.UnlockedStftRunRequest;
        slot.UnlockedStftRunRequest = null;
        if (request is null)
        {
            if (slot.Binding is not null) await slot.Binding.LoadAtSecondsAsync(PositionSeconds);
            return;
        }
        var remaining = LinkCoordinator.GetTargetState(slot.SourceAlgorithmId);
        var focusChannel = remaining?.FocusChannel;
        if (remaining?.LockedWindow is { } lockedWindow)
        {
            var linked = ReviewExactLinkedWindowRequest.Create(request, "stft", lockedWindow.StartSeconds,
                lockedWindow.EndSeconds, focusChannel);
            if (linked.Config.TryGetProperty("channel", out var linkedChannel) && linkedChannel.ValueKind == System.Text.Json.JsonValueKind.String)
                StftParameters.Channel = linkedChannel.GetString();
            slot.UnlockedStftRunRequest = request;
            await DetachSlotAsync(slot);
            await AttachOnDemandSlotAsync(slot, linked, analysisLifetime.Token, lockedWindow.EndSeconds);
            return;
        }
        if (!string.IsNullOrWhiteSpace(focusChannel))
        {
            var linked = ReviewExactLinkedWindowRequest.WithStftChannel(request, focusChannel);
            StftParameters.Channel = focusChannel;
            slot.UnlockedStftRunRequest = request;
            await DetachSlotAsync(slot);
            await AttachOnDemandSlotAsync(slot, linked, analysisLifetime.Token, PositionSeconds);
            return;
        }
        if (request.Config.TryGetProperty("channel", out var channel) && channel.ValueKind == System.Text.Json.JsonValueKind.String)
            StftParameters.Channel = channel.GetString();
        await DetachSlotAsync(slot);
        await AttachFullRunSlotAsync(slot, request, analysisLifetime.Token);
    }

    private async Task ApplyToRbpAsync(ReviewAnalysisCardViewModel slot, ReviewLinkTargetPreview preview)
    {
        if (!string.IsNullOrWhiteSpace(preview.EffectiveFocusChannel))
            RbpParameters.Channel = preview.EffectiveFocusChannel;
        if (preview.EffectiveBand?.BandId is { } bandId)
            RbpAnalysis.SelectedTopomapBandId = bandId;
        if (preview.EffectiveWindow is { } win)
        {
            var source = slot.UnlockedRbpRunRequest ?? slot.ActiveRunRequest ??
                slot.Coordinator.CurrentSnapshot?.ToRunRequest();
            if (source is null)
                throw new InvalidOperationException("当前 RBP 缺少可恢复的科学配置快照，无法安全锁定联动区间。");
            slot.UnlockedRbpRunRequest ??= source;
            var linked = ReviewRbpLinkedWindowRequest.Create(source, win.StartSeconds, win.EndSeconds);
            RbpAnalysis.LockWindow(win.StartSeconds, win.EndSeconds);
            slot.RaiseWindowStateChanged();
            await DetachSlotAsync(slot);
            await AttachOnDemandSlotAsync(slot, linked, analysisLifetime.Token, win.EndSeconds);
        }
    }

    private async Task RestoreRbpDynamicWindowAsync(ReviewAnalysisCardViewModel slot)
    {
        var request = slot.UnlockedRbpRunRequest;
        slot.UnlockedRbpRunRequest = null;
        if (!RbpAnalysis.IsWindowLocked)
        {
            if (request is null) return;
            await DetachSlotAsync(slot);
            await AttachOnDemandSlotAsync(slot, request, analysisLifetime.Token);
            slot.RaiseWindowStateChanged();
            return;
        }
        RbpAnalysis.UnlockWindow();
        slot.RaiseWindowStateChanged();
        if (request is null)
        {
            RbpAnalysis.SetStatus("无法恢复动态窗口：原 RBP 配置快照缺失，请重新打开分析面板。");
            return;
        }
        await DetachSlotAsync(slot);
        await AttachOnDemandSlotAsync(slot, request, analysisLifetime.Token);
        slot.RaiseWindowStateChanged();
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

    private static Task RequestSlotWindowIfBoundAsync(ReviewAnalysisCardViewModel slot, double startSeconds) =>
        slot.Binding is not null ? slot.Binding.LoadAtSecondsAsync(startSeconds) : Task.CompletedTask;

    private Task RefreshUnlinkedTargetAsync(ReviewAnalysisCardViewModel slot)
    {
        RestoreLinkedDurationOption(slot.SourceAlgorithmId);
        return slot.SourceAlgorithmId switch
        {
        "rbp" => RestoreRbpDynamicWindowAsync(slot),
        "psd" => RestorePsdDynamicWindowAsync(slot),
        "stft" => RestoreStftDynamicWindowAsync(slot),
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
}
