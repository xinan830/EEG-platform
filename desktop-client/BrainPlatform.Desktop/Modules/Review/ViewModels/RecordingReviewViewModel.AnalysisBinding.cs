using System.Diagnostics;
using BrainPlatform.Desktop.Infrastructure.Diagnostics;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

/// <summary>Per-slot cursor binding, topomap projection, and playback fan-out.</summary>
public sealed partial class RecordingReviewViewModel
{
    public async Task AttachAnalysisAsync(string runId, CancellationToken cancellationToken = default)
    {
        if (activeAnalysisSlot is { } slot)
        {
            await DetachSlotAsync(slot);
            cancellationToken.ThrowIfCancellationRequested();
            var binding = CreateSlotBinding(slot, slot.Coordinator);
            binding.AttachRun(runId);
            await LoadAttachedSlotAsync(slot, binding, cancellationToken);
            return;
        }
        await OpenOrAttachLegacyRunAsync(runId, cancellationToken);
    }

    public async Task AttachOnDemandAnalysisAsync(AnalysisRunRequest request,
        CancellationToken cancellationToken = default)
    {
        if (activeAnalysisSlot is null)
            throw new InvalidOperationException("当前回溯页未打开任何分析面板。");
        await AttachOnDemandSlotAsync(activeAnalysisSlot, request, cancellationToken);
    }

    internal void AttachBindingForTest(ReviewAnalysisCoordinator coordinator, ReviewAnalysisBinding binding)
    {
        var slot = new ReviewAnalysisCardViewModel(this, "rbp", coordinator.AlgorithmDisplayName,
            ReviewAnalysisPanelKind.Rbp, null, coordinator, PositionSeconds)
        {
            Binding = binding,
        };
        OpenAnalysisSlots.Add(slot);
        RebuildDockCollections();
        SetActiveSlot(slot);
    }

    private async Task OpenOrAttachLegacyRunAsync(string runId, CancellationToken cancellationToken)
    {
        var fallback = analysisCoordinators.Values.FirstOrDefault()
            ?? throw new InvalidOperationException("当前回溯页未配置分析 provider。");
        var slot = CreateSlot(fallback.AlgorithmId);
        OpenAnalysisSlots.Add(slot);
        RebuildDockCollections();
        SetActiveSlot(slot);
        var binding = CreateSlotBinding(slot, slot.Coordinator);
        binding.AttachRun(runId);
        await LoadAttachedSlotAsync(slot, binding, cancellationToken);
    }

    private async Task AttachOnDemandSlotAsync(ReviewAnalysisCardViewModel slot, AnalysisRunRequest request,
        CancellationToken cancellationToken, double? loadAtSeconds = null)
    {
        var coordinator = slot.Coordinator;
        if (!coordinator.SupportsOnDemandWindows)
            throw new InvalidOperationException("当前回溯页未启用按需动态窗口。");
        var algorithm = await coordinator.GetAlgorithmAsync(cancellationToken).WaitAsync(cancellationToken);
        cancellationToken.ThrowIfCancellationRequested();
        var binding = CreateSlotBinding(slot, coordinator);
        binding.AttachOnDemand(request, algorithm);
        slot.ActiveRunRequest = request;
        await LoadAttachedSlotAsync(slot, binding, cancellationToken, loadAtSeconds);
    }

    private ReviewAnalysisBinding CreateSlotBinding(ReviewAnalysisCardViewModel slot, ReviewAnalysisCoordinator coordinator)
    {
        var binding = new ReviewAnalysisBinding(coordinator, analysisRecording?.Id ?? recordingId,
            samplingRateHz, checked((long)Math.Round(DurationSeconds * samplingRateHz,
                MidpointRounding.AwayFromZero)), analysisRecording);
        slot.Binding = binding;
        binding.PropertyChanged += (_, e) => OnSlotBindingChanged(slot, binding, e);
        return binding;
    }

    private async Task LoadAttachedSlotAsync(ReviewAnalysisCardViewModel slot, ReviewAnalysisBinding binding,
        CancellationToken cancellationToken, double? loadAtSeconds = null)
    {
        slot.IsStale = false;
        if (ReferenceEquals(activeAnalysisSlot, slot)) RaiseAnalysisPropertiesChanged();
        try { await binding.LoadAtSecondsAsync(loadAtSeconds ?? PositionSeconds, cancellationToken); }
        catch
        {
            if (ReferenceEquals(binding, slot.Binding)) await DetachSlotAsync(slot);
            throw;
        }
        cancellationToken.ThrowIfCancellationRequested();
        if (slot.IsClosed || !ReferenceEquals(binding, slot.Binding)) return;
        binding.SetPlaybackActive(playback.IsPlaying && !isTimelineDragging, playback.Snapshot.Generation);
        if (ReferenceEquals(activeAnalysisSlot, slot)) RaiseAnalysisPropertiesChanged();
    }

    public async ValueTask DetachAnalysisAsync()
    {
        var slots = OpenAnalysisSlots.ToArray();
        await Task.WhenAll(slots.Select(DetachSlotAsync));
    }

    private async Task DetachSlotAsync(ReviewAnalysisCardViewModel slot)
    {
        if (slot.AlgorithmId == "iapf") IapfAnalysis.Fit.Clear();
        if (slot.IsSpectralInspection) await DetachSpectralSlotAsync(slot);
        TryCancelStandaloneRequest(slot);

        slot.AwaitingTopomap = false;
        Interlocked.Increment(ref slot.TopomapRequestRevision);
        slot.TopomapCancellation?.Cancel();
        slot.TopomapCancellation?.Dispose();
        slot.TopomapCancellation = null;
        slot.PendingTopomap = Task.CompletedTask;
        slot.SetTopomapFailure(null);
        if (slot.AlgorithmId == "rbp") RbpAnalysis.ClearTopomap();
        if (slot.AlgorithmId == "psd") PsdAnalysis.ClearTopomap();

        var binding = slot.Binding;
        if (binding is null) return;
        slot.Binding = null;
        slot.ApplyPresentation(null);
        slot.RaiseWindowStateChanged();
        if (ReferenceEquals(activeAnalysisSlot, slot)) RaiseAnalysisPropertiesChanged();
        await binding.DisposeAsync();
    }

    public Task LoadAnalysisAtCurrentPositionAsync() =>
        Task.WhenAll(OpenAnalysisSlots.Select(LoadCurrentSlotAsync));

    private Task LoadCurrentSlotAsync(ReviewAnalysisCardViewModel slot)
    {
        if (HasLockedWindow(slot.AlgorithmId) || (slot.AlgorithmId == "rbp" && RbpAnalysis.IsWindowLocked))
            return Task.CompletedTask;
        if (slot.IsSpectralInspection) return RequestSpectralWindowAsync(slot, PositionSeconds);
        if (slot.SupportsWindowCursorControl) return UpdateWindowFollowAsync(slot);
        return slot.Binding?.LoadAtSecondsAsync(PositionSeconds) ?? Task.CompletedTask;
    }

    private void OnSlotBindingChanged(ReviewAnalysisCardViewModel slot, ReviewAnalysisBinding sender,
        System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (!ReferenceEquals(sender, slot.Binding)) return;
        if (e.PropertyName == nameof(ReviewAnalysisBinding.IsLoading) && !sender.IsLoading)
        {
            if (sender.CurrentWindow is { Status: not "available" } window && ReviewInputNotice.ForWindow(window) is { } notice)
                slot.ReportInputBlock(notice);
            else if (sender.LoadFailure is { } error) slot.ReportDispatchFailure(error);
            else if (sender.CurrentWindow?.Status == "available")
            {
                slot.ClearDispatchFailure();
                if (slot.AlgorithmId is "rbp" or "psd" or "stft" && !HasLockedWindow(slot.AlgorithmId))
                    _ = NotifyLinkSourceChangedAsync(slot.AlgorithmId);
            }
        }
        if (e.PropertyName == nameof(ReviewAnalysisBinding.CurrentWindow))
        {
            if (slot.AlgorithmId is "rbp" or "psd" or "stft" && slot.CurrentWindow?.Status == "available" &&
                !HasAcceptedSpectralWindow(slot))
                throw new InvalidOperationException("结果采样范围与锁定区间不一致，已拒绝绑定。");
            slot.ApplyPresentation(slot.CurrentWindow);
            if (slot.AlgorithmId == "rbp" && RbpAnalysis.IsTopomapSelected)
                slot.PendingTopomap = RefreshRbpTopomapAsync(slot);
            if (slot.AlgorithmId == "psd" && PsdAnalysis.IsTopomapSelected)
                slot.PendingTopomap = RefreshPsdTopomapAsync(slot);
        }
        if (e.PropertyName == nameof(ReviewAnalysisBinding.StatusText))
        {
            slot.AnalysisPreparationText = slot.CurrentWindow is null && !HasFullRunPresentation(slot)
                ? slot.AnalysisStatusText
                : slot.AlgorithmId == "rbp" && RbpAnalysis.IsWindowLocked && !RbpAnalysis.HasResult
                    ? RbpAnalysis.StatusText : "";
            RaiseActiveSlotPreparationIfSame(slot);
        }
        slot.RaiseWindowStateChanged();
        if (ReferenceEquals(activeAnalysisSlot, slot)) RaiseAnalysisPropertiesChanged();
    }

    private async Task RefreshRbpTopomapAsync(ReviewAnalysisCardViewModel slot)
    {
        slot.SetTopomapFailure(null);
        slot.TopomapCancellation?.Cancel();
        slot.TopomapCancellation?.Dispose();
        var requestRevision = Interlocked.Increment(ref slot.TopomapRequestRevision);
        slot.AwaitingTopomap = true;
        slot.TopomapCancellation = new CancellationTokenSource();
        var token = slot.TopomapCancellation.Token;
        var coordinator = slot.Coordinator;
        var window = slot.CurrentWindow;
        var provider = coordinator.GetCapability<IReviewTopomapProvider>();
        if (window is null || provider is null || (RbpAnalysis.IsWindowLocked && !RbpAnalysis.HasResult))
        {
            slot.AwaitingTopomap = false;
            RbpAnalysis.ClearTopomap();
            return;
        }
        try
        {
            var loadTimer = Stopwatch.StartNew();
            var fields = string.IsNullOrEmpty(RbpAnalysis.SelectedTopomapBandId)
                ? new[] { "delta", "theta", "alpha", "beta", "gamma" }
                    .Select(band => $"rbp.{RbpAnalysis.SelectedTopomapPowerType}.{band}").ToArray()
                : new[] { RbpAnalysis.SelectedFieldId };
            var result = await provider.LoadTopomapAsync(window, token, fields);
            if (token.IsCancellationRequested || requestRevision != Volatile.Read(ref slot.TopomapRequestRevision) ||
                !ReferenceEquals(window, slot.CurrentWindow)) return;
            if (result is null || (result.Status == "ready" &&
                !MatchesLockedRange(slot, result.WindowStartSeconds, result.WindowEndSeconds)))
            {
                RbpAnalysis.ClearTopomap();
                slot.SetTopomapFailure("地形图不可用或返回区间与锁定区间不一致。");
                return;
            }
            slot.SetTopomapFailure(ReviewInputNotice.ForTopomap(result));
            if (RbpAnalysis.ApplyTopomapIfAvailable(result))
            {
                // The topomap endpoint owns its actual EEG window. It can differ
                // from the cursor lookup window, so followers must be refreshed
                // after the displayed map (not just its request) is accepted.
                slot.AwaitingTopomap = false;
                _ = NotifyLinkSourceChangedAsync("rbp");
                var bindTimer = Stopwatch.StartNew();
                if (DesktopLog.PerformanceDiagnosticsEnabled)
                {
                    var gridCells = result?.Fields.Sum(field =>
                        (long)(field.Grid?.Width ?? 0) * (field.Grid?.Height ?? 0)) ?? 0;
                    DesktopLog.Info(
                        $"review_topomap_perf stage=bind" +
                        $" window_id={result?.RunId ?? "none"}" +
                        $" cursor_sample={window.CursorSample}" +
                        $" fields={result?.Fields.Count ?? 0}" +
                        $" grid_cells={gridCells}" +
                        $" load_ms={loadTimer.Elapsed.TotalMilliseconds:0.0}" +
                        $" bind_ms={bindTimer.Elapsed.TotalMilliseconds:0.0}");
                }
            }
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception exception) when (!token.IsCancellationRequested)
        {
            RbpAnalysis.ClearTopomap();
            slot.SetTopomapFailure($"地形图读取失败：{exception.Message}");
        }
        finally { if (slot.TopomapRequestRevision == requestRevision) slot.AwaitingTopomap = false; }
    }

    private void OnRbpTopomapPropertyChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (GetOpenSlot("rbp") is not { } rbpSlot) return;
        if (e.PropertyName == nameof(RbpReviewAnalysisViewModel.SelectedTopomapBandId))
        {
            if (!LinkCoordinator.IsProgrammaticSyncActive) ReleaseEditedLink(rbpSlot);
            if (!RbpAnalysis.IsTopomapSelected) _ = NotifyLinkSourceChangedAsync("rbp");
        }
        if (e.PropertyName is nameof(RbpReviewAnalysisViewModel.SelectedChart) or
                nameof(RbpReviewAnalysisViewModel.SelectedTopomapPowerType) or
                nameof(RbpReviewAnalysisViewModel.SelectedTopomapBandId))
        {
            if (RbpAnalysis.IsWindowLocked && rbpSlot.CurrentWindow is null) return;
            if (RbpAnalysis.IsTopomapSelected)
            {
                if (rbpSlot.CurrentWindow is null && rbpSlot.Binding?.RunId is not null)
                    _ = rbpSlot.Binding.LoadAtSecondsAsync(PositionSeconds);
                else
                    rbpSlot.PendingTopomap = RefreshRbpTopomapAsync(rbpSlot);
            }
            else
            {
                CancelTopomapRequest(rbpSlot);
            }
        }
    }

    private async Task RefreshPsdTopomapAsync(ReviewAnalysisCardViewModel slot)
    {
        slot.SetTopomapFailure(null);
        slot.TopomapCancellation?.Cancel();
        slot.TopomapCancellation?.Dispose();
        var requestRevision = Interlocked.Increment(ref slot.TopomapRequestRevision);
        slot.AwaitingTopomap = true;
        slot.TopomapCancellation = new CancellationTokenSource();
        var token = slot.TopomapCancellation.Token;
        var coordinator = slot.Coordinator;
        var window = slot.CurrentWindow;
        var provider = coordinator.GetCapability<IReviewTopomapProvider>();
        var useSummary = PsdAnalysis.IsSummaryScopeSelected && slot.Binding?.RunId is { Length: > 0 };
        if (provider is null || (!useSummary && window is null))
        {
            slot.AwaitingTopomap = false;
            PsdAnalysis.ClearTopomap();
            if (provider is null)
            {
                const string reason = "当前 PSD 数据源不支持地形图，请切换到频谱后重试。";
                PsdAnalysis.SetTopomapStatus(reason);
                slot.SetTopomapFailure(reason);
            }
            return;
        }
        try
        {
            var fieldIds = PsdAnalysis.SelectedTopomapFieldIds;
            var result = useSummary
                ? await provider.LoadSummaryTopomapAsync(slot.Binding!.RunId!, token, fieldIds)
                : await provider.LoadTopomapAsync(window!, token, fieldIds);
            if (!token.IsCancellationRequested && requestRevision == Volatile.Read(ref slot.TopomapRequestRevision) &&
                (useSummary ? PsdAnalysis.IsSummaryScopeSelected : ReferenceEquals(window, slot.CurrentWindow)))
            {
                if (result is null || (result.Status == "ready" &&
                    !MatchesLockedRange(slot, result.WindowStartSeconds, result.WindowEndSeconds)))
                {
                    PsdAnalysis.ClearTopomap();
                    PsdAnalysis.SetTopomapStatus("地形图不可用或返回区间与锁定区间不一致。");
                    slot.SetTopomapFailure(PsdAnalysis.StatusText);
                    return;
                }
                PsdAnalysis.ApplyTopomap(result);
                slot.SetTopomapFailure(ReviewInputNotice.ForTopomap(result));
                if (result.Status != "ready") return;
                slot.AwaitingTopomap = false;
                _ = NotifyLinkSourceChangedAsync("psd");
            }
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception exception) when (!token.IsCancellationRequested)
        {
            PsdAnalysis.ClearTopomap();
            PsdAnalysis.SetTopomapStatus($"PSD 地形图读取失败：{exception.Message}");
            slot.SetTopomapFailure(PsdAnalysis.StatusText);
        }
        finally { if (slot.TopomapRequestRevision == requestRevision) slot.AwaitingTopomap = false; }
    }

    private void CancelTopomapRequest(ReviewAnalysisCardViewModel slot)
    {
        slot.SetTopomapFailure(null);
        slot.PendingTopomap = Task.CompletedTask;
        slot.AwaitingTopomap = false;
        Interlocked.Increment(ref slot.TopomapRequestRevision);
        slot.TopomapCancellation?.Cancel();
        if (slot.AlgorithmId == "psd") PsdAnalysis.ClearTopomap();
        if (slot.AlgorithmId == "rbp") RbpAnalysis.ClearTopomap();
    }

    private void RaiseAnalysisPropertiesChanged()
    {
        RaisePropertyChanged(nameof(ActiveAnalysisSlot));
        RaisePropertyChanged(nameof(CurrentAnalysisWindow));
        RaisePropertyChanged(nameof(TargetAnalysisCursorSample));
        RaisePropertyChanged(nameof(DisplayedAnalysisCursorSample));
        RaisePropertyChanged(nameof(AnalysisWindowState));
        RaisePropertyChanged(nameof(IsAnalysisTargetDisplayed));
        RaisePropertyChanged(nameof(IsAnalysisLoading));
        RaisePropertyChanged(nameof(AnalysisStatusText));
        RaisePropertyChanged(nameof(IsAnalysisAttached));
        RaisePropertyChanged(nameof(AnalysisPreparationText));
        RaisePropertyChanged(nameof(AnalysisPanelStartSeconds));
        RaisePropertyChanged(nameof(ActiveAnalysisPanel));
        RaisePropertyChanged(nameof(ActiveAnalysisPanelKind));
        RaisePropertyChanged(nameof(IsRbpAnalysisPanelOpen));
        RaisePropertyChanged(nameof(IsPsdAnalysisPanelOpen));
        RaisePropertyChanged(nameof(IsStftAnalysisPanelOpen));
        RaisePropertyChanged(nameof(IsSpectralValuesPanelOpen));
        RaisePropertyChanged(nameof(IsCustomFrequencyInspectionPanelOpen));
        RaisePropertyChanged(nameof(IsConnectivityAnalysisPanelOpen));
        RaisePropertyChanged(nameof(IsSleepStagingAnalysisPanelOpen));
        RaisePropertyChanged(nameof(IsMicrostatesAnalysisPanelOpen));
        RaisePropertyChanged(nameof(IsSpecparamAnalysisPanelOpen));
        RaisePropertyChanged(nameof(IsEntropyAnalysisPanelOpen));
        RaisePropertyChanged(nameof(IsPacAnalysisPanelOpen));
        RaisePropertyChanged(nameof(IsDynamicConnectivityAnalysisPanelOpen));
        RaisePropertyChanged(nameof(IsEnvelopeCapAnalysisPanelOpen));
        RaisePropertyChanged(nameof(IsGaussianHmmAnalysisPanelOpen));
        RaisePropertyChanged(nameof(IsSourceLocalizationAnalysisPanelOpen));
        RaisePropertyChanged(nameof(IsFaaAnalysisPanelOpen));
        RaisePropertyChanged(nameof(IsIapfAnalysisPanelOpen));
        RaisePropertyChanged(nameof(IsThetaBetaAnalysisPanelOpen));
        RaisePropertyChanged(nameof(IsBrainbeatAnalysisPanelOpen));
        RaisePropertyChanged(nameof(ActiveScalarParameters));
        RaisePropertyChanged(nameof(ActiveScalarAnalysis));
        RaisePropertyChanged(nameof(HasSecondaryScalarChannel));
        RaisePropertyChanged(nameof(AnalysisPanelTitle));
    }
}
