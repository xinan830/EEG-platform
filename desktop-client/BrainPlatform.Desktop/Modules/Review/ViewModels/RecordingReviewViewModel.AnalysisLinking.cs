using System.Globalization;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;
using BrainPlatform.Desktop.Modules.Review.Comparison;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    public ReviewAnalysisLinkCoordinator LinkCoordinator { get; } = new();
    public bool IsCrossPanelLinkingEnabled => ReviewLinkFeatureGate.IsCrossPanelLinkingEnabled;
    public bool IsComparisonWorkbenchEnabled => ComparisonFeatureGate.IsComparisonWorkbenchEnabled;
    public bool IsSignalQualityCenterEnabled => BrainPlatform.Desktop.Modules.Review.Quality.SignalQualityFeatureGate.IsSignalQualityCenterEnabled;

    public async Task<SignalQualityCenterViewModel> CreateSignalQualityCenterViewModelAsync()
    {
        var (id, _, _) = await EnsureBackendRecordingForPreprocessingAsync(analysisLifetime.Token);
        var sha = analysisRecording?.SourceSha256;
        return new SignalQualityCenterViewModel(
            analysisAlgorithmClient as ISignalQualityClient, id,
            () => (0.0, Math.Max(0.0, DurationSeconds)),
            () => ResolveRequiredAnalysisMontage(analysisRecording!)?.Id,
            () => Preprocessing.BuildPayload(allowArtifactRemoval: true),
            () => !isDisposing && analysisRecording?.Id == id && analysisRecording.SourceSha256 == sha
                && !Preprocessing.AreScientificInputsBlocked);
    }

    private ComparisonWorkbenchViewModel? comparisonWorkbench;
    public ComparisonWorkbenchViewModel ComparisonWorkbench =>
        comparisonWorkbench ??= new ComparisonWorkbenchViewModel(analysisAlgorithmClient as IComparisonClient);
    public event Action<string>? LinkDialogRequested;

    public FrozenComparisonSide CaptureFrozenComparisonSide(string conditionLabel)
    {
        if (activeAnalysisSlot is not { IsStale:false } active)
            throw new InvalidOperationException("请先选择已完成分析的面板。");
        if (!ReviewLinkCapabilities.IsLinkablePanel(active.AlgorithmId))
            throw new InvalidOperationException($"面板 {active.AlgorithmId} 不支持冻结至 A/B 对比工作台。");
        if (!CanFreezeDisplayedResult(active))
            throw new InvalidOperationException("当前结果尚未就绪或已失效，请完成计算后再固定对比。");
        // A/B freezes the displayed coverage; ordinary links carry the outer selection.
        var snap = CaptureLinkSnapshot(active.AlgorithmId, active.CompletedWindow);
        if (!snap.Window.IsValid)
            throw new InvalidOperationException("当前面板没有可冻结的分析窗，请先完成分析。");
        var band = snap.Band?.BandId;
        var (minHz, maxHz) = SpecparamAnalysis.ResolveSelectedFreqBounds();
        return new FrozenComparisonSide(
            RecordingId: snap.RecordingId,
            RecordingLabel: analysisRecording?.OriginalName ?? snap.RecordingId,
            SourceSha256: snap.SourceSha256,
            ConditionLabel: conditionLabel,
            StartSeconds: snap.Window.StartSeconds,
            EndSeconds: snap.Window.EndSeconds,
            MontageId: snap.MontageId,
            SelectedReference: snap.SelectedReference,
            ChannelNames: snap.EffectiveChannels.ToArray(),
            LowHz: 1.0d,
            HighHz: 50.0d,
            NotchHz: 50.0d,
            Band: band is ("delta" or "theta" or "alpha" or "beta" or "gamma" or "low_gamma" or "broadband") ? band :
                snap.Band is { LowHz: > 0, HighHz: > 0 } ? "custom" : "unselected",
            ConnectivityMetric: ConnectivityAnalysis.SelectedMetric,
            SpecparamFreqMinHz: minHz,
            SpecparamFreqMaxHz: maxHz,
            SpecparamMode: SpecparamAnalysis.SelectedAperiodicMode,
            Preprocessing: Preprocessing.BuildPayload(allowArtifactRemoval: true),
            SnapshotDigest: snap.InputDigest, CustomLowHz: snap.Band?.LowHz,
            CustomHighHz: snap.Band?.HighHz, SpecparamMaxPeaks: SpecparamAnalysis.SelectedMaxPeaks);
    }

    internal void RequestOpenLinkDialog(string sourcePanelId) => LinkDialogRequested?.Invoke(sourcePanelId);

    internal bool HasLockedWindow(string panelId) =>
        LinkCoordinator.GetTargetState(panelId)?.LockedWindow is not null;

    internal bool TryGetLockedWindow(string panelId, out ReviewLinkedWindow? lockedWindow)
    {
        lockedWindow = LinkCoordinator.GetTargetState(panelId)?.LockedWindow;
        return lockedWindow is not null;
    }

    public ReviewAnalysisLinkSnapshot CaptureLinkSnapshot(
        string sourcePanelId,
        ReviewLinkedWindow? windowOverride = null,
        ReviewLinkedBand? bandOverride = null)
    {
        var sourceSlot = GetOpenSlot(sourcePanelId);
        var sourceTitle = sourceSlot?.CardHeaderTitle ?? sourcePanelId;
        var montage = analysisRecording is not null ? ResolveRequiredAnalysisMontage(analysisRecording) : null;
        var montageId = montage?.Id ?? "unregistered";
        var selectedRef = montage is not null ? ResolveStructuredRecordingReference(montage) : "REF";
        var prepId = JsonSerializer.Serialize(Preprocessing.BuildPayload(allowArtifactRemoval: true));
        var effChannels = montage is not null
            ? montage.Outputs.Where(o => o.Available).Select(o => o.Label).Where(l => !string.IsNullOrWhiteSpace(l)).ToArray()
            : Array.Empty<string>();

        var window = (windowOverride ?? ResolveSourceWindow(sourcePanelId, sourceSlot)).OnSampleGrid();
        var band = bandOverride ?? ResolveSourceBand(sourcePanelId);
        var focusChannel = ResolveSourceFocusChannel(sourcePanelId);
        var recId = analysisRecording?.Id ?? recordingId;
        var sha = analysisRecording?.SourceSha256 ?? string.Empty;
        var rev = LinkCoordinator.NextRevision();
        var digest = ReviewAnalysisLinkSnapshot.ComputeInputDigest(
            recId, sha, montageId, selectedRef, prepId, window, band, focusChannel, effChannels);

        return new ReviewAnalysisLinkSnapshot(
            rev, recId, sha, montageId, selectedRef, prepId,
            sourcePanelId, sourceTitle, window, band, focusChannel, effChannels, digest);
    }

    public IReadOnlyList<ReviewLinkTargetPreview> PreviewLinks(
        ReviewAnalysisLinkSnapshot snapshot,
        IEnumerable<string>? targetPanelIds = null,
        LinkFieldScope requestedScope = LinkFieldScope.All) =>
        LinkCoordinator.Preview(
            snapshot,
            targetPanelIds ?? ReviewLinkCapabilities.AllTargetPanelIds,
            BuildTargetRuntimeInfo,
            requestedScope);

    private sealed record LinkCommit(ReviewAnalysisLinkSnapshot Snapshot, ReviewLinkTargetPreview[] Targets,
        LinkApplyMode Mode, LinkFieldScope Scope, bool IsPropagation = false);

    public Task ApplyLinkBatchAsync(
        ReviewAnalysisLinkSnapshot snapshot,
        IEnumerable<ReviewLinkTargetPreview> previews,
        LinkApplyMode mode,
        LinkFieldScope followScope) =>
        DispatchCursor(ReviewCursorDispatchEvent.LinkApplied,
            new(snapshot, previews.Where(p => p.CanApply).DistinctBy(p => p.TargetPanelId).ToArray(), mode, followScope));

    private async Task CommitLinksAsync(LinkCommit commit)
    {
        if (!IsCrossPanelLinkingEnabled) return;
        var (snapshot, targets, mode, followScope, propagation) = commit;
        if (mode == LinkApplyMode.FollowSource && targets.Any(p =>
            LinkCoordinator.WouldCreateCycle(snapshot.SourcePanelId, p.TargetPanelId)))
            throw new InvalidOperationException("持续跟随会形成循环，请先解除已有跟随。");
        var updates = targets.Select(p => (Preview: p, State: LinkCoordinator.Apply(snapshot, p, mode, followScope))).ToArray();
        RefreshWaveformLinkHighlight();
        if (!propagation) RefreshAllSlotLinkBanners();
        try
        {
            await Task.WhenAll(updates.Select(update =>
                ApplyLinkStateToTargetSlotAsync(snapshot, update.Preview, update.State)));
        }
        finally { if (!propagation) RefreshAllSlotLinkBanners(); }
    }

    public async Task<bool> ApplySourcePanelOverrideAsync(
        ReviewAnalysisLinkSnapshot snapshot,
        LinkFieldScope overrideScope)
    {
        if (!IsCrossPanelLinkingEnabled || overrideScope == LinkFieldScope.None) return false;
        var preview = ReviewLinkCapabilities.EvaluateTarget(
            snapshot.SourcePanelId, snapshot, BuildTargetRuntimeInfo(snapshot.SourcePanelId), overrideScope);
        if (!preview.CanApply) return false;
        var commit = ApplyLinkBatchAsync(snapshot, [preview], LinkApplyMode.ApplyOnce, LinkFieldScope.None);
        var state = LinkCoordinator.GetTargetState(snapshot.SourcePanelId);
        await commit;
        return state is not null && LinkCoordinator.GetTargetState(snapshot.SourcePanelId) == state &&
            GetOpenSlot(snapshot.SourcePanelId) is { } slot && CanFreezeDisplayedResult(slot);
    }

    // A manual edit replaces only the edited linked field. Keep an independent
    // time lock in force and let the panel's normal refresh handle the edit.
    private void ReleaseEditedLink(ReviewAnalysisCardViewModel slot, bool channel = false)
    {
        var state = LinkCoordinator.GetTargetState(slot.AlgorithmId);
        if (state is null || (channel ? !state.HasLockedChannel : !state.HasLockedBand)) return;
        if (!channel && state.SourcePanelId == SessionOwner) independentSessionBands.Add(slot.AlgorithmId);
        var field = channel ? LinkFieldScope.FocusChannel : LinkFieldScope.FrequencyBand;
        slot.RefreshLinkState(LinkCoordinator.UnlinkField(slot.AlgorithmId, field));
        if (!channel) ReconcileSessionResult(slot);
        RefreshWaveformLinkHighlight();
    }

    public async Task UnlinkTargetFieldAsync(string targetPanelId, LinkFieldScope field)
    {
        if (Session?.Members.Contains(targetPanelId) == true)
        {
            if (field.HasFlag(LinkFieldScope.TimeWindow))
            {
                await UnlinkTargetAsync(targetPanelId);
                return;
            }
            if (field.HasFlag(LinkFieldScope.FrequencyBand)) independentSessionBands.Add(targetPanelId);
        }
        InvalidateLinkedSourceMotion(targetPanelId);
        LinkCoordinator.UnlinkField(targetPanelId, field);
        RefreshAllSlotLinkBanners();
        if (GetOpenSlot(targetPanelId) is { IsClosed: false } slot)
        {
            if (field.HasFlag(LinkFieldScope.FrequencyBand)) ReconcileSessionResult(slot);
            if (field.HasFlag(LinkFieldScope.TimeWindow) ||
                (targetPanelId is "psd" or "stft" && field.HasFlag(LinkFieldScope.FocusChannel)))
                await RefreshUnlinkedTargetAsync(slot);
        }
    }

    public async Task UnlinkTargetAsync(string targetPanelId)
    {
        var leaving = RemoveMember(targetPanelId);
        var hadLinkedState = LinkCoordinator.GetTargetState(targetPanelId) is not null;
        InvalidateLinkedSourceMotion(targetPanelId);
        LinkCoordinator.UnlinkTarget(targetPanelId);
        RefreshAllSlotLinkBanners();
        if (leaving && GetOpenSlot(targetPanelId) is { SupportsWindowCursorControl: false } spectrum &&
            CanFreezeDisplayedResult(spectrum))
        {
            detachedSpectra.Add(targetPanelId);
            if (targetPanelId == "rbp") RbpAnalysis.UnlockWindow();
            return;
        }
        if (leaving && GetOpenSlot(targetPanelId) is { SupportsWindowCursorControl: true } independent)
        {
            if (HasPendingWindowRequest(targetPanelId)) TryCancelStandaloneRequest(independent);
            independent.SetFollowCursorSilently(false);
            OnSlotFollowCursorChanged(independent, false);
            linkedDurationRestoreValues.Remove(targetPanelId);
            return;
        }
        if (hadLinkedState && GetOpenSlot(targetPanelId) is { IsClosed: false } slot)
        {
            await RefreshUnlinkedTargetAsync(slot);
        }
    }

    internal void RefreshAllSlotLinkBanners()
    {
        foreach (var slot in OpenAnalysisSlots)
            slot.RefreshLinkState(LinkCoordinator.GetTargetState(slot.AlgorithmId));
        RefreshWaveformLinkHighlight();
    }

    internal void RefreshSlotLinkBanner(string panelId, ReviewTargetLinkState? state)
    {
        if (GetOpenSlot(panelId) is { } slot)
            slot.RefreshLinkState(state);
        RefreshWaveformLinkHighlight();
    }

    private void FlushDeferredLinkResults()
    {
        if (IsPlaying || isTimelineDragging || isDisposing) return;
        foreach (var panel in LinkDispatch.TakeDeferred())
        {
            if (HasAcceptedLinkSource(panel))
                _ = NotifyLinkSourceChangedAsync(panel);
        }
    }

    internal async Task NotifyLinkSourceChangedAsync(string sourcePanelId)
    {
        if (!IsCrossPanelLinkingEnabled || LinkCoordinator.IsProgrammaticSyncActive) return;
        if (IsPlaying || isTimelineDragging)
        {
            LinkDispatch.Defer(sourcePanelId);
            return;
        }
        if (isDisposing || LinkDispatch.IsMoving(sourcePanelId)) return;
        if (!HasAcceptedLinkSource(sourcePanelId)) return;

        var followers = LinkCoordinator.SnapshotAllStates().Values
            .Where(s => s.IsLinked && s.ApplyMode == LinkApplyMode.FollowSource &&
                        !s.FrozenBySourceClose && s.FollowScope != LinkFieldScope.None &&
                        string.Equals(s.SourcePanelId, sourcePanelId, StringComparison.Ordinal))
            .ToArray();
        if (followers.Length == 0) return;

        var generation = LinkDispatch.Begin(sourcePanelId, moving: false);
        var snapshot = CaptureLinkSnapshot(sourcePanelId);
        // All live targets get the same accepted snapshot before waiting for
        // slow solvers. Individual slot revisions still own cancellation.
        await Task.WhenAll(followers.Select(ApplyFollowerAsync));

        async Task ApplyFollowerAsync(ReviewTargetLinkState f)
        {
            if (!LinkDispatch.IsCurrent(sourcePanelId, generation) ||
                isDisposing ||
                LinkCoordinator.GetTargetState(f.TargetPanelId) != f) return;
            var preview = ReviewLinkCapabilities.EvaluateTarget(
                f.TargetPanelId, snapshot, BuildTargetRuntimeInfo(f.TargetPanelId), f.FollowScope);
            if (!preview.CanApply)
            {
                if (GetOpenSlot(f.TargetPanelId) is { } blocked)
                {
                    TryCancelStandaloneRequest(blocked);
                    blocked.RebindCancellation?.Cancel();
                    blocked.PreparationCancellation?.Cancel();
                    CancelTopomapRequest(blocked);
                    blocked.Binding?.DetachRun();
                    blocked.IsStale = true;
                    blocked.AnalysisPreparationText = preview.BlockingReason ?? "当前联动输入不可用";
                    blocked.ReportInputBlock(blocked.AnalysisPreparationText);
                }
                return;
            }
            var task = DispatchCursor(ReviewCursorDispatchEvent.LinkApplied,
                new(snapshot, [preview], LinkApplyMode.FollowSource, f.FollowScope, IsPropagation: true));
            var updatedState = LinkCoordinator.GetTargetState(f.TargetPanelId);
            try { await task; }
            catch (OperationCanceledException) { return; }
            catch (Exception error)
            {
                if (!isDisposing && LinkCoordinator.GetTargetState(f.TargetPanelId) == updatedState &&
                    GetOpenSlot(f.TargetPanelId) is { } failed)
                {
                    failed.IsStale = true;
                    failed.ReportDispatchFailure(error);
                    failed.AnalysisPreparationText = $"联动计算失败：{error.Message}";
                }
                return;
            }
            if (!LinkDispatch.IsCurrent(sourcePanelId, generation)) return;
            if (LinkCoordinator.GetTargetState(f.TargetPanelId) == updatedState)
                RefreshSlotLinkBanner(f.TargetPanelId, updatedState);
        }
    }

    internal double AnalysisSampleRate => analysisRecording?.SamplingRateHz ?? samplingRateHz;

    private ReviewLinkedWindow ResolveSourceWindow(string sourcePanelId, ReviewAnalysisCardViewModel? sourceSlot)
    {
        var sfreq = analysisRecording?.SamplingRateHz ?? samplingRateHz;
        if (sourcePanelId == "rbp" && RbpAnalysis.IsTopomapSelected &&
            RbpAnalysis.DisplayedWindowRange is { } rbpMapRange)
            return new(rbpMapRange.StartSeconds, rbpMapRange.EndSeconds, null, null, sfreq,
                "RBP 当前地形图实际窗口");
        if (sourcePanelId == "psd" && PsdAnalysis.DisplayedWindowRange is { } psdRange)
            return new(psdRange.StartSeconds, psdRange.EndSeconds, null, null, sfreq,
                "PSD 当前显示结果实际窗口");
        if (sourcePanelId == "rbp" && !RbpAnalysis.IsWindowLocked && RbpAnalysis.IsFullRunLoaded &&
            RbpAnalysis.CurrentCursorWindowRange is { } rbpCur)
            return new(rbpCur.StartSeconds, rbpCur.EndSeconds, null, null, sfreq, "RBP 当前游标窗");
        if (sourcePanelId == "stft" && !HasLockedWindow("stft") && StftAnalysis.IsFullRunLoaded &&
            StftAnalysis.CurrentCursorWindowRange is { } stftCur)
            return new(stftCur.StartSeconds, stftCur.EndSeconds, null, null, sfreq, "STFT 当前游标窗");
        if (sourceSlot?.CurrentWindow?.Window is { } win && win.EndSample > win.StartSample)
        {
            var startS = sfreq > 0 ? win.StartSample / sfreq : PositionSeconds;
            var endS = sfreq > 0 ? win.EndSample / sfreq : startS + 10.0d;
            return new(startS, endS, win.StartSample, win.EndSample, sfreq, $"{sourcePanelId} 已完成分析窗");
        }
        if (sourceSlot is { IsStale: false, CompletedWindow: { } completed })
            return sourceSlot.RequestedRange ?? completed;

        if (TryGetLockedWindow(sourcePanelId, out var locked) && locked is not null) return locked;
        return new(0, 0, null, null, sfreq, "尚无已确认的结果窗口");
    }

    private ReviewLinkedBand? ResolveSourceBand(string sourcePanelId)
    {
        var range = sourcePanelId == "psd" ? PsdAnalysis.CustomBand : RbpAnalysis.CustomBand;
        if ((sourcePanelId == "psd" && PsdAnalysis.IsCustomBand) ||
            (sourcePanelId == "rbp" && RbpAnalysis.SelectedTopomapBandId == "custom"))
            return new("custom", range.Low, range.High, null, "bandpass", $"{range.Low}–{range.High} Hz");
        if (sourcePanelId == "psd" && !string.IsNullOrWhiteSpace(PsdAnalysis.SelectedTopomapBandId))
            return MapStandardBand(PsdAnalysis.SelectedTopomapBandId);
        if (sourcePanelId == "rbp" && !string.IsNullOrWhiteSpace(RbpAnalysis.SelectedTopomapBandId))
            return MapStandardBand(RbpAnalysis.SelectedTopomapBandId);
        if (sourcePanelId == "source_localization" && SourceLocalizationAnalysis.TryGetRequestedBand(out var bId, out var lo, out var hi, out _))
            return new(bId, lo, hi, null, "bandpass", $"{bId} ({lo:0.##}–{hi:0.##} Hz)");
        if (sourcePanelId == "connectivity") return MapStandardBand(ConnectivityAnalysis.SelectedBand);
        if (sourcePanelId == "dynamic_connectivity") return MapStandardBand(DynamicConnectivityAnalysis.SelectedBand);
        if (sourcePanelId == "envelope_cap") return MapStandardBand(EnvelopeCapAnalysis.SelectedBand);
        if (sourcePanelId == "gaussian_hmm") return MapStandardBand(GaussianHmmAnalysis.SelectedBand);
        return null;
    }

    private string? ResolveSourceFocusChannel(string sourcePanelId) => sourcePanelId switch
    {
        "psd" => PsdAnalysis.SelectedChannel,
        "rbp" => RbpParameters.Channel,
        "stft" => StftParameters.Channel,
        "specparam" => SpecparamAnalysis.SelectedChannel,
        "entropy" => EntropyAnalysis.SelectedChannel,
        "pac" => PacAnalysis.SelectedChannel,
        _ => null,
    };

    private static ReviewLinkedBand? MapStandardBand(string bandId) => bandId.ToLowerInvariant() switch
    {
        "delta" => new("delta", 1.0d, 4.0d, null, "bandpass", "Delta (1–4 Hz)"),
        "theta" => new("theta", 4.0d, 8.0d, null, "bandpass", "Theta (4–8 Hz)"),
        "alpha" => new("alpha", 8.0d, 13.0d, null, "bandpass", "Alpha (8–13 Hz)"),
        "beta" => new("beta", 13.0d, 30.0d, null, "bandpass", "Beta (13–30 Hz)"),
        "gamma" => new("gamma", 30.0d, 50.0d, null, "bandpass", "Gamma (30–50 Hz)"),
        "low_gamma" => new("low_gamma", 30.0d, 40.0d, null, "bandpass", "Low Gamma (30–40 Hz)"),
        _ => null,
    };
}
