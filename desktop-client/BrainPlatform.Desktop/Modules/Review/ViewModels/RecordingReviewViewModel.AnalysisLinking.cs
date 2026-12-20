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
        if (!ReviewLinkCapabilities.IsLinkablePanel(active.SourceAlgorithmId))
            throw new InvalidOperationException($"面板 {active.SourceAlgorithmId} 不支持冻结至 A/B 对比工作台。");
        var snap = CaptureLinkSnapshot(active.SourceAlgorithmId);
        if (snap.Window.OriginDescription.StartsWith("游标对齐窗", StringComparison.Ordinal))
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

    internal (double StartSeconds, double EndSeconds, double WindowSeconds) ResolveCenteredOrLockedWindow(
        string panelId, double defaultWindowSeconds, double minWindowSeconds, double maxWindowSeconds = double.MaxValue)
    {
        if (TryGetLockedWindow(panelId, out var locked) && locked is not null)
        {
            var span = Math.Max(0.1d, locked.EndSeconds - locked.StartSeconds);
            return (locked.StartSeconds, locked.EndSeconds, span);
        }
        var clampedSpan = Math.Clamp(defaultWindowSeconds, minWindowSeconds, Math.Max(minWindowSeconds, Math.Min(maxWindowSeconds, DurationSeconds)));
        var start = DurationSeconds > clampedSpan
            ? Math.Clamp(PositionSeconds - clampedSpan * 0.5d, 0.0d, Math.Max(0.0d, DurationSeconds - clampedSpan))
            : 0.0d;
        var end = DurationSeconds > 0.0d ? Math.Min(DurationSeconds, start + clampedSpan) : start + clampedSpan;
        return (start, end, Math.Max(0.1d, end - start));
    }

    internal (double StartSeconds, double? EndSeconds) ResolveIntervalOrLockedWindow(
        string panelId, double selectedIntervalSeconds)
    {
        if (TryGetLockedWindow(panelId, out var locked) && locked is not null)
            return (locked.StartSeconds, locked.EndSeconds);
        if (selectedIntervalSeconds > 0.0d && DurationSeconds > selectedIntervalSeconds)
        {
            var start = Math.Clamp(PositionSeconds - selectedIntervalSeconds * 0.5d, 0.0d, Math.Max(0.0d, DurationSeconds - selectedIntervalSeconds));
            return (start, start + selectedIntervalSeconds);
        }
        return (0.0d, null);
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

        var window = windowOverride ?? ResolveSourceWindow(sourcePanelId, sourceSlot);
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

    public async Task ApplyLinkBatchAsync(
        ReviewAnalysisLinkSnapshot snapshot,
        IEnumerable<ReviewLinkTargetPreview> previews,
        LinkApplyMode mode,
        LinkFieldScope followScope)
    {
        if (!IsCrossPanelLinkingEnabled) return;
        foreach (var preview in previews.Where(p => p.CanApply))
        {
            var state = LinkCoordinator.Apply(snapshot, preview, mode, followScope);
            await ApplyLinkStateToTargetSlotAsync(snapshot, preview, state);
        }
        RefreshAllSlotLinkBanners();
    }

    public async Task UnlinkTargetFieldAsync(string targetPanelId, LinkFieldScope field)
    {
        var updated = LinkCoordinator.UnlinkField(targetPanelId, field);
        RefreshSlotLinkBanner(targetPanelId, updated);
        if (field.HasFlag(LinkFieldScope.TimeWindow) && GetOpenSlot(targetPanelId) is { IsClosed: false } slot)
            await RefreshUnlinkedTargetAsync(slot);
    }

    public void UnlinkTarget(string targetPanelId)
    {
        LinkCoordinator.UnlinkTarget(targetPanelId);
        RefreshSlotLinkBanner(targetPanelId, null);
    }

    internal void RefreshAllSlotLinkBanners()
    {
        foreach (var slot in OpenAnalysisSlots)
            slot.RefreshLinkState(LinkCoordinator.GetTargetState(slot.SourceAlgorithmId));
    }

    internal void RefreshSlotLinkBanner(string panelId, ReviewTargetLinkState? state)
    {
        if (GetOpenSlot(panelId) is { } slot)
            slot.RefreshLinkState(state);
    }

    internal void ResetAllAnalysisLinks()
    {
        ++syncGeneration;
        activeSyncLayout = null;
        linkedResults.Clear();
        LinkCoordinator.ResetSession();
        RefreshAllSlotLinkBanners();
    }

    internal async Task NotifyLinkSourceChangedAsync(string sourcePanelId)
    {
        if (!IsCrossPanelLinkingEnabled || LinkCoordinator.IsProgrammaticSyncActive) return;
        if (!string.Equals(LinkCoordinator.ActiveSourcePanelId, sourcePanelId, StringComparison.Ordinal)) return;

        var followers = LinkCoordinator.SnapshotAllStates().Values
            .Where(s => s.IsLinked && s.ApplyMode == LinkApplyMode.FollowSource &&
                        !s.FrozenBySourceClose && s.FollowScope != LinkFieldScope.None &&
                        string.Equals(s.SourcePanelId, sourcePanelId, StringComparison.Ordinal))
            .ToArray();
        if (followers.Length == 0) return;

        var snapshot = CaptureLinkSnapshot(sourcePanelId);
        foreach (var f in followers)
        {
            if (LinkCoordinator.ActiveSourcePanelId != sourcePanelId ||
                LinkCoordinator.GetTargetState(f.TargetPanelId) != f) continue;
            var preview = ReviewLinkCapabilities.EvaluateTarget(
                f.TargetPanelId, snapshot, BuildTargetRuntimeInfo(f.TargetPanelId), f.FollowScope);
            if (!preview.CanApply)
            {
                if (GetOpenSlot(f.TargetPanelId) is { } blocked)
                {
                    blocked.IsStale = true;
                    blocked.AnalysisPreparationText = preview.BlockingReason ?? "当前联动输入不可用";
                }
                continue;
            }
            var updatedState = LinkCoordinator.Apply(snapshot, preview, LinkApplyMode.FollowSource, f.FollowScope);
            await ApplyLinkStateToTargetSlotAsync(snapshot, preview, updatedState);
            if (LinkCoordinator.GetTargetState(f.TargetPanelId) == updatedState)
                RefreshSlotLinkBanner(f.TargetPanelId, updatedState);
        }
    }

    internal ReviewLinkTargetRuntimeInfo BuildTargetRuntimeInfo(string targetPanelId)
    {
        var slot = GetOpenSlot(targetPanelId);
        var montage = analysisRecording is not null ? ResolveRequiredAnalysisMontage(analysisRecording) : null;
        var allOutputs = montage?.Outputs.Where(o => o.Available).Select(o => o.Label).ToArray() ?? [];
        var cortical = allOutputs.Where(l => !l.StartsWith("EOG", StringComparison.OrdinalIgnoreCase) &&
                                             !l.StartsWith("ECG", StringComparison.OrdinalIgnoreCase) &&
                                             !l.StartsWith("EMG", StringComparison.OrdinalIgnoreCase)).ToArray();
        var excluded = allOutputs.Except(cortical, StringComparer.OrdinalIgnoreCase).ToArray();
        var locked = LinkCoordinator.GetTargetState(targetPanelId)?.LockedWindow;

        ReviewLinkTargetRuntimeInfo info = targetPanelId switch
        {
            "source_localization" => new(
                targetPanelId, "3D 源定位 (模板)", slot is not null, SourceLocalizationAnalysis.HasData,
                DurationSeconds, Preprocessing.AreScientificInputsBlocked,
                Preprocessing.HasUnsavedChannelIdentities ? "通道身份尚未保存，源定位已暂停。" : Preprocessing.ReferenceStatusText,
                allOutputs, cortical, excluded,
                SourceLocalizationAnalysis.LatestResponse?.StartSeconds ?? locked?.StartSeconds,
                SourceLocalizationAnalysis.LatestResponse?.EndSeconds ?? locked?.EndSeconds,
                SourceLocalizationAnalysis.SelectedBandId,
                SourceLocalizationAnalysis.LatestResponse?.Provenance?.LowHz,
                SourceLocalizationAnalysis.LatestResponse?.Provenance?.HighHz,
                null, LinkCoordinator.GetTargetState(targetPanelId)?.LastInputDigest,
                SourceLocalizationGateAvailable: SourceLocalizationAnalysis.GateStatus?.Available ?? !SourceLocalizationAnalysis.IsGateBlocked,
                SourceLocalizationGateReason: SourceLocalizationAnalysis.GateReasonText),
            "psd" => new(targetPanelId, "PSD 功率谱", slot is not null, PsdAnalysis.HasResult, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText, PsdAnalysis.Channels.Count > 0 ? PsdAnalysis.Channels : allOutputs, cortical, excluded,
                slot?.CurrentWindow?.Window is { } pw && samplingRateHz > 0 ? pw.StartSample / samplingRateHz : locked?.StartSeconds,
                slot?.CurrentWindow?.Window is { } pw2 && samplingRateHz > 0 ? pw2.EndSample / samplingRateHz : locked?.EndSeconds,
                PsdAnalysis.SelectedTopomapBandId, null, null, PsdAnalysis.SelectedChannel,
                LinkCoordinator.GetTargetState(targetPanelId)?.LastInputDigest),
            "rbp" => new(targetPanelId, "RBP 相对带功率", slot is not null, RbpAnalysis.HasResult, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText, RbpParameters.Channels.Count > 0 ? RbpParameters.Channels : allOutputs, cortical, excluded,
                slot?.CurrentWindow?.Window is { } rw && samplingRateHz > 0 ? rw.StartSample / samplingRateHz : locked?.StartSeconds,
                slot?.CurrentWindow?.Window is { } rw2 && samplingRateHz > 0 ? rw2.EndSample / samplingRateHz : locked?.EndSeconds,
                RbpAnalysis.SelectedTopomapBandId, null, null, RbpParameters.Channel,
                LinkCoordinator.GetTargetState(targetPanelId)?.LastInputDigest),
            "stft" => new(targetPanelId, "STFT 时频图", slot is not null, StftAnalysis.HasResult, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText, StftParameters.Channels.Count > 0 ? StftParameters.Channels : allOutputs, cortical, excluded,
                locked?.StartSeconds, locked?.EndSeconds, null, 1.0d, 50.0d, StftParameters.Channel,
                LinkCoordinator.GetTargetState(targetPanelId)?.LastInputDigest),
            "specparam" => new(targetPanelId, "FOOOF 谱分解", slot is not null, SpecparamAnalysis.HasData, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText,
                SpecparamAnalysis.AvailableChannels.Count > 0 ? SpecparamAnalysis.AvailableChannels : cortical, cortical, excluded,
                locked?.StartSeconds, locked?.EndSeconds,
                SpecparamAnalysis.SelectedFreqRangeId, null, null, SpecparamAnalysis.SelectedChannel,
                LinkCoordinator.GetTargetState(targetPanelId)?.LastInputDigest),
            "connectivity" => new(targetPanelId, "静态功能连接", slot is not null, ConnectivityAnalysis.HasData, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText,
                allOutputs, cortical, excluded, locked?.StartSeconds, locked?.EndSeconds,
                ConnectivityAnalysis.SelectedBand, null, null, null, LinkCoordinator.GetTargetState(targetPanelId)?.LastInputDigest),
            "dynamic_connectivity" => new(targetPanelId, "动态连接状态", slot is not null, DynamicConnectivityAnalysis.HasData, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText,
                allOutputs, cortical, excluded, locked?.StartSeconds, locked?.EndSeconds,
                DynamicConnectivityAnalysis.SelectedBand, null, null, null, LinkCoordinator.GetTargetState(targetPanelId)?.LastInputDigest,
                DynamicConnectivityAnalysis.SelectedWindowSeconds, DynamicConnectivityAnalysis.SelectedStepSeconds),
            "envelope_cap" => new(targetPanelId, "包络共激活 (CAP)", slot is not null, EnvelopeCapAnalysis.HasData, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText,
                allOutputs, cortical, excluded, locked?.StartSeconds, locked?.EndSeconds,
                EnvelopeCapAnalysis.SelectedBand, null, null, null, LinkCoordinator.GetTargetState(targetPanelId)?.LastInputDigest),
            "gaussian_hmm" => new(targetPanelId, "Gaussian-HMM", slot is not null, GaussianHmmAnalysis.HasData, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText,
                allOutputs, cortical, excluded, locked?.StartSeconds, locked?.EndSeconds,
                GaussianHmmAnalysis.SelectedBand, null, null, null, LinkCoordinator.GetTargetState(targetPanelId)?.LastInputDigest),
            "entropy" => new(targetPanelId, "熵值复杂度地图", slot is not null, EntropyAnalysis.HasData, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText,
                EntropyAnalysis.AvailableChannels.Count > 0 ? EntropyAnalysis.AvailableChannels : cortical, cortical, excluded,
                locked?.StartSeconds, locked?.EndSeconds,
                null, 1.0d, 40.0d, EntropyAnalysis.SelectedChannel, LinkCoordinator.GetTargetState(targetPanelId)?.LastInputDigest),
            "microstates" => new(targetPanelId, "脑电微状态", slot is not null, MicrostatesAnalysis.HasData, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText,
                allOutputs, cortical, excluded, locked?.StartSeconds, locked?.EndSeconds,
                MicrostatesAnalysis.SelectedBandpass, null, null, null, LinkCoordinator.GetTargetState(targetPanelId)?.LastInputDigest),
            "pac" => new(targetPanelId, "PAC 相位耦合", slot is not null, PacAnalysis.HasData, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText,
                PacAnalysis.AvailableChannels.Count > 0 ? PacAnalysis.AvailableChannels : cortical, cortical, excluded,
                locked?.StartSeconds, locked?.EndSeconds,
                null, null, null, PacAnalysis.SelectedChannel, LinkCoordinator.GetTargetState(targetPanelId)?.LastInputDigest),
            _ => new(targetPanelId, targetPanelId, slot is not null, false, DurationSeconds, false, null, allOutputs, cortical, excluded, null, null, null, null, null, null, null),
        };
        return slot is { IsStale: false } ? info : info with { HasExistingResult = false, LastInputDigest = null };
    }

    private readonly Dictionary<string,(ReviewAnalysisCardViewModel Slot,string Id,ReviewLinkedWindow Window)> linkedResults = new();

    private void RememberLinkResult(string panel, ReviewAnalysisCardViewModel slot, double start, double end)
    {
        if (!double.IsFinite(start) || !double.IsFinite(end) || end <= start || slot.IsClosed) return;
        var window = new ReviewLinkedWindow(start, end, null, null,
            analysisRecording?.SamplingRateHz ?? samplingRateHz, "已完成分析窗");
        linkedResults[panel] = (slot, analysisRecording?.Id ?? recordingId, window);
        if (!IsPlaying) _ = NotifyLinkSourceChangedAsync(panel);
    }

    private ReviewLinkedWindow ResolveSourceWindow(string sourcePanelId, ReviewAnalysisCardViewModel? sourceSlot)
    {
        var sfreq = analysisRecording?.SamplingRateHz ?? samplingRateHz;
        if (sourceSlot is { IsStale:false } && linkedResults.TryGetValue(sourcePanelId,out var last)
            && last.Slot == sourceSlot && last.Id == (analysisRecording?.Id ?? recordingId))
            return last.Window;
        if (sourceSlot?.CurrentWindow?.Window is { } win && win.EndSample > win.StartSample)
        {
            var startS = sfreq > 0 ? win.StartSample / sfreq : PositionSeconds;
            var endS = sfreq > 0 ? win.EndSample / sfreq : startS + 10.0d;
            return new(startS, endS, win.StartSample, win.EndSample, sfreq, $"{sourcePanelId} 已完成分析窗");
        }
        if (sourcePanelId == "source_localization" && SourceLocalizationAnalysis.LatestResponse is { Available: true } sl)
            return new(sl.StartSeconds, sl.EndSeconds, null, null, sfreq, "源定位当前窗");

        if (TryGetLockedWindow(sourcePanelId, out var locked) && locked is not null) return locked;
        var span = Math.Clamp(20.0d, 4.0d, Math.Max(4.0d, DurationSeconds));
        var s = DurationSeconds > span ? Math.Clamp(PositionSeconds - span * 0.5d, 0.0d, Math.Max(0.0d, DurationSeconds - span)) : 0.0d;
        var e = DurationSeconds > 0.0d ? Math.Min(DurationSeconds, s + span) : s + span;
        long? sIdx = sfreq > 0 ? checked((long)Math.Floor(s * sfreq)) : null;
        long? eIdx = sfreq > 0 ? checked((long)Math.Floor(e * sfreq)) : null;
        return new(s, e, sIdx, eIdx, sfreq, string.Create(CultureInfo.InvariantCulture, $"游标对齐窗 [{s:F1}, {e:F1}) s"));
    }

    private ReviewLinkedBand? ResolveSourceBand(string sourcePanelId)
    {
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
