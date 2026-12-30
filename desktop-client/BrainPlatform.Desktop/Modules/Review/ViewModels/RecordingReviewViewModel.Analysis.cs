using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Montages.Domain;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

/// <summary>Multi-panel algorithm lifecycle; each open panel owns an isolated coordinator and binding.</summary>
public sealed partial class RecordingReviewViewModel
{
    private readonly SemaphoreSlim recordingRegistrationGate = new(1, 1);
    private bool hasUnresolvedAnalysisMontage;
    private bool loadingAnalysisParameters;
    private readonly LatestDelayedTask analysisUpdater = new();
    private readonly Dictionary<ReviewAnalysisCardViewModel, long> pendingAnalysisRefreshes = new();

    internal async Task OpenAnalysisAsync(string algorithmId)
    {
        if (IsStandalonePanelId(algorithmId))
        {
            if (analysisCoordinators.Count == 0) throw new InvalidOperationException("回放页未配置后端分析协调器。");
        }
        else if (algorithmId is SpectralValuesPanelId or CustomFrequencyInspectionPanelId
            ? !analysisCoordinators.ContainsKey("psd") || !analysisCoordinators.ContainsKey("rbp")
            : !analysisCoordinators.ContainsKey(algorithmId) || !analysisPanels.ContainsKey(algorithmId))
            throw new InvalidOperationException($"回放页未配置 {algorithmId} 算法。");

        if (GetOpenSlot(algorithmId) is { } existing)
        {
            FocusAnalysisSlot(algorithmId);
            if (await TryRefreshStandaloneSlotAsync(existing)) { }
            else if (existing.IsStale || !existing.IsAnalysisAttached)
            {
                existing.AnalysisPanelStartSeconds = PositionSeconds;
                existing.IsStale = false;
                await PrepareSlotAsync(existing, analysisLifetime.Token);
            }
            return;
        }

        var slot = ShowNewAnalysisSlot(algorithmId);
        await PrepareSlotAsync(slot, analysisLifetime.Token);
    }

    private ReviewAnalysisCardViewModel ShowNewAnalysisSlot(string algorithmId)
    {
        var slot = CreateSlot(algorithmId);
        if (!slot.IsBottomPreferred && RightDockedAnalysisSlots.Count >= MaxRightDockedPanels)
        {
            slot.IsFloating = true;
            notifications?.PublishInformation($"右侧停靠区最多同屏展示 {MaxRightDockedPanels} 个算法，已将「{slot.DisplayName}」以独立窗口打开。");
        }
        else if (!slot.IsBottomPreferred)
        {
            foreach (var right in OpenAnalysisSlots.Where(item => !item.IsBottomPreferred))
                right.IsMaximized = false;
        }

        OpenAnalysisSlots.Add(slot);
        RebuildDockCollections();
        SetActiveSlot(slot);
        fallbackAnalysisPanelStartSeconds = slot.AnalysisPanelStartSeconds;
        return slot;
    }

    internal async Task CloseAnalysisAsync()
    {
        var slots = OpenAnalysisSlots.ToArray();
        if (slots.Length == 0)
        {
            SetActiveSlot(null);
            fallbackAnalysisPreparationText = "算法面板已关闭。";
            RaisePropertyChanged(nameof(AnalysisPreparationText));
            return;
        }
        foreach (var slot in slots) MarkSlotClosed(slot);
        if (slots.Any(slot => slot.AlgorithmId == "rbp")) RbpAnalysis.UnlockWindow();
        OpenAnalysisSlots.Clear();
        RebuildDockCollections();
        SetActiveSlot(null);
        await Task.WhenAll(slots.Select(CloseSlotRuntimeAsync));
        if (!IsAnalysisPanelOpen)
        {
            fallbackAnalysisPreparationText = "算法面板已关闭。";
            RaisePropertyChanged(nameof(AnalysisPreparationText));
        }
    }

    public async Task CloseAnalysisAsync(string algorithmId)
    {
        if (GetOpenSlot(algorithmId) is not { } slot) return;
        if (algorithmId == "rbp")
        {
            RbpAnalysis.UnlockWindow();
            slot.UnlockedRbpRunRequest = null;
        }
        MarkSlotClosed(slot);
        OpenAnalysisSlots.Remove(slot);
        RebuildDockCollections();
        if (ReferenceEquals(activeAnalysisSlot, slot))
            SetActiveSlot(OpenAnalysisSlots.LastOrDefault());
        await CloseSlotRuntimeAsync(slot);
        if (!IsAnalysisPanelOpen)
        {
            fallbackAnalysisPreparationText = "算法面板已关闭。";
            RaisePropertyChanged(nameof(AnalysisPreparationText));
        }
    }

    private ReviewAnalysisCardViewModel CreateSlot(string algorithmId)
    {
        if (IsStandalonePanelId(algorithmId))
            return CreateStandaloneSlot(algorithmId);
        var sourceId = algorithmId is SpectralValuesPanelId or CustomFrequencyInspectionPanelId ? "psd" : algorithmId;
        var coordinator = CreateSlotCoordinator(sourceId);
        if (algorithmId == SpectralValuesPanelId)
            return new ReviewAnalysisCardViewModel(this, algorithmId, "频段数值核查", ReviewAnalysisPanelKind.SpectralValues, null, coordinator, PositionSeconds);
        if (algorithmId == CustomFrequencyInspectionPanelId)
            return new ReviewAnalysisCardViewModel(this, algorithmId, "自定义频段", ReviewAnalysisPanelKind.CustomFrequencyInspection, null, coordinator, PositionSeconds);
        var registration = analysisPanels[algorithmId];
        return new ReviewAnalysisCardViewModel(this, algorithmId, registration.DisplayName,
            registration.PanelKind, registration, coordinator, PositionSeconds);
    }

    private ReviewAnalysisCoordinator CreateSlotCoordinator(string sourceAlgorithmId)
    {
        var primary = analysisCoordinators[sourceAlgorithmId];
        var inUse = OpenAnalysisSlots.Any(slot =>
            ReferenceEquals(slot.Coordinator, primary) ||
            ReferenceEquals(slot.Binding?.Coordinator, primary) ||
            ReferenceEquals(slot.SpectralRbpBinding?.Coordinator, primary));
        if (!inUse) return primary;
        if (analysisAlgorithmClient is not null && analysisPanels.TryGetValue(sourceAlgorithmId, out var registration))
            return registration.CreateCoordinator(analysisAlgorithmClient);
        return primary.CloneForSlot();
    }

    private void MarkSlotClosed(ReviewAnalysisCardViewModel slot)
    {
        RemoveMember(slot.AlgorithmId);
        InvalidateLinkedSourceMotion(slot.AlgorithmId);
        if (slot.AlgorithmId == "iapf") IapfAnalysis.Fit.Clear();
        slot.IsClosed = true;
        slot.ClearLoading();
        pendingAnalysisRefreshes.Remove(slot);
        slot.RebindCancellation?.Cancel();
        slot.PreparationCancellation?.Cancel();
        slot.ConfigurationRevision++;
        slot.Binding?.DetachRun();
        slot.SpectralRbpBinding?.DetachRun();
        if (slot.AlgorithmId == SpectralValuesPanelId) ClearSpectralValuesSlot(slot);
        if (slot.AlgorithmId == CustomFrequencyInspectionPanelId) ClearCustomFrequencySlot(slot);
        TryClearStandaloneSlot(slot);
        RestoreLinkedDurationOption(slot.AlgorithmId);
        LinkCoordinator.OnSourcePanelClosed(slot.AlgorithmId);
        LinkCoordinator.OnTargetPanelClosed(slot.AlgorithmId);
        RefreshAllSlotLinkBanners();
        slot.ApplyPresentation(null);
    }

    private async Task CloseSlotRuntimeAsync(ReviewAnalysisCardViewModel slot)
    {
        await slot.PreparationGate.WaitAsync();
        try { await DetachSlotAsync(slot); }
        finally { slot.PreparationGate.Release(); }
    }

    private async Task PrepareSlotAsync(ReviewAnalysisCardViewModel slot, CancellationToken cancellationToken)
    {
        slot.RebindCancellation?.Cancel();
        slot.PreparationCancellation?.Cancel();
        using var preparation = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken, analysisLifetime.Token);
        slot.PreparationCancellation = preparation;
        var token = preparation.Token;
        var revision = slot.ConfigurationRevision;
        try
        {
            await slot.PreparationGate.WaitAsync(token);
            try
            {
                token.ThrowIfCancellationRequested();
                if (slot.IsClosed || revision != slot.ConfigurationRevision) return;
                slot.ClearDispatchFailure();
                await DetachSlotAsync(slot);
                token.ThrowIfCancellationRequested();
                if (slot.IsClosed || revision != slot.ConfigurationRevision) return;
                if (await TryRefreshStandaloneSlotAsync(slot, token)) return;

                using var loading = slot.BeginLoading($"正在计算 {slot.CardHeaderTitle}…");
                slot.AnalysisPreparationText = $"正在准备 {slot.Coordinator.AlgorithmDisplayName}…";
                RaiseActiveSlotPreparationIfSame(slot);

                var recorded = await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
                token.ThrowIfCancellationRequested();
                var algorithm = await slot.Coordinator.GetAlgorithmAsync(token).WaitAsync(token);
                var rbpAlgorithm = slot.IsSpectralInspection
                    ? await analysisCoordinators["rbp"].GetAlgorithmAsync(token).WaitAsync(token) : null;
                token.ThrowIfCancellationRequested();

                var selection = montageSelection.Capture();
                var montage = ResolveAnalysisMontage(recorded, selection);
                hasUnresolvedAnalysisMontage = selection.SelectedMontage is not null && montage is null;
                if (hasUnresolvedAnalysisMontage)
                    throw new ReviewInputMappingException("montage_snapshot_unavailable",
                        "后端没有当前导联快照，不能沿用旧导联结果。", "montage");
                var inputs = await ResolvePreprocessingAnalysisInputsAsync(recorded, montage, algorithm, token);
                token.ThrowIfCancellationRequested();
                if (slot.IsClosed || revision != slot.ConfigurationRevision || selection.Revision != montageSelection.Revision)
                    return;

                montage = inputs.Montage;
                var panel = analysisPanels[slot.SourceAlgorithmId];
                loadingAnalysisParameters = true;
                try
                {
                    panel.InitializeForSelection(inputs.Recording, algorithm, selection, montage);
                    if (rbpAlgorithm is not null)
                        analysisPanels["rbp"].InitializeForSelection(inputs.Recording, rbpAlgorithm, selection, montage);
                }
                finally { loadingAnalysisParameters = false; }

                var duration = recorded.DurationSeconds ?? DurationSeconds;
                var rate = recorded.SamplingRateHz ?? samplingRateHz;
                var config = panel.BuildConfigurationForSelection(duration, rate, selection, montage);
                config = AttachActivePreprocessing(config, algorithm);
                if (slot.IsClosed || selection.Revision != montageSelection.Revision) return;

                var request = new AnalysisRunRequest(recorded.Id, "official_algorithm", config);
                slot.ActiveRunRequest = request;
                if (rbpAlgorithm is not null)
                {
                    AttachSpectralRbp(slot, rbpAlgorithm, selection, montage);
                    var binding = CreateSlotBinding(slot, slot.Coordinator);
                    binding.AttachOnDemand(request, algorithm);
                    slot.IsStale = false;
                    slot.RaiseWindowStateChanged();
                    RaiseAnalysisPropertiesChanged();
                    await RequestSpectralWindowAsync(slot, PositionSeconds, cancellationToken: token);
                }
                else
                    await AttachPreparedRunAsync(slot, request, token);

                token.ThrowIfCancellationRequested();
                slot.AnalysisPreparationText = slot.CurrentWindow is null && !HasFullRunPresentation(slot)
                    ? slot.AnalysisStatusText
                    : "";
                RaiseActiveSlotPreparationIfSame(slot);
            }
            finally { slot.PreparationGate.Release(); }
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception exception)
        {
            if (token.IsCancellationRequested || slot.IsClosed || revision != slot.ConfigurationRevision) return;
            if (slot.AlgorithmId == SpectralValuesPanelId) SpectralValues.Clear($"数值准备失败：{exception.Message}");
            if (slot.AlgorithmId == CustomFrequencyInspectionPanelId) CustomFrequencyInspection.Clear($"数值准备失败：{exception.Message}");
            slot.AnalysisPreparationText = $"算法准备失败：{exception.Message}";
            slot.ReportDispatchFailure(exception);
            RaiseActiveSlotPreparationIfSame(slot);
            throw;
        }
        finally
        {
            if (ReferenceEquals(slot.PreparationCancellation, preparation)) slot.PreparationCancellation = null;
        }
    }

    private void RaiseActiveSlotPreparationIfSame(ReviewAnalysisCardViewModel slot)
    {
        if (ReferenceEquals(activeAnalysisSlot, slot))
            RaisePropertyChanged(nameof(AnalysisPreparationText));
    }

    private void UpdateAlgorithmMontageInputs(RegisteredRecording recording,
        WorkspaceMontageSelectionSnapshot<MontageProfile> previousSelection,
        WorkspaceMontageSelectionSnapshot<MontageProfile> selectedSelection)
    {
        var previous = ResolveAnalysisMontage(recording, previousSelection);
        var selected = ResolveAnalysisMontage(recording, selectedSelection);
        hasUnresolvedAnalysisMontage = selectedSelection.SelectedMontage is not null && selected is null;
        if (hasUnresolvedAnalysisMontage) return;

        loadingAnalysisParameters = true;
        try
        {
            foreach (var panel in analysisPanels.Values)
                panel.RefreshForSelection(recording, previousSelection, selectedSelection, previous, selected);
            PsdAnalysis.SetChannels(PsdParameters.Channels);
            RbpAnalysis.InitializeChannels(RbpParameters.ResolveAnalysisChannels(selected));
            if (IsSpectralValuesSlotOpen || IsCustomFrequencySlotOpen)
            {
                SpectralValues.InitializeChannels(PsdParameters.Channels);
                CustomFrequencyInspection.InitializeChannels(PsdParameters.Channels);
            }
        }
        finally { loadingAnalysisParameters = false; }
    }

    private static HistoricalMontageDescriptor? ResolveAnalysisMontage(RegisteredRecording recording,
        WorkspaceMontageSelectionSnapshot<MontageProfile> selection)
    {
        if (selection.ConfirmedRawId is { } id)
            return recording.MontageCatalogue?.SingleOrDefault(item => item.Available && item.Id == id)
                ?? throw new ReviewInputMappingException("montage_snapshot_unavailable",
                    "原始通道映射已改变，请重新打开录音并核实参考。", "montage");
        return selection.SelectedMontage is not { } selected ? null : recording.MontageCatalogue?.FirstOrDefault(item =>
            string.Equals(item.Id, selected.Id, StringComparison.Ordinal) ||
            string.Equals(item.SourceProfileId, selected.Id, StringComparison.Ordinal));
    }

    private HistoricalMontageDescriptor? ResolveRequiredAnalysisMontage(RegisteredRecording recording)
    {
        var selected = montageSelection.Capture();
        var montage = ResolveAnalysisMontage(recording, selected);
        if (selected.SelectedMontage is not null && montage is null)
            throw new ReviewInputMappingException("montage_snapshot_unavailable",
                "后端没有当前导联快照，不能沿用旧导联结果。", "montage");
        return montage;
    }

    private void InvalidateAnalysisConfiguration() => InvalidateSlots(OpenAnalysisSlots.ToArray());

    private void InvalidateSlots(IReadOnlyList<ReviewAnalysisCardViewModel> slots)
    {
        if (slots.Count == 0) return;
        var scientificBlock = Preprocessing.AreScientificInputsBlocked
            ? Preprocessing.HasUnsavedChannelIdentities ? "通道身份尚未保存，分析已暂停。" : Preprocessing.ReferenceStatusText
            : null;
        var shouldSchedule = false;
        foreach (var slot in slots)
        {
            InvalidateLinkedSourceMotion(slot.AlgorithmId);
            slot.RebindCancellation?.Cancel();
            slot.PreparationCancellation?.Cancel();
            if (slot.AlgorithmId == SpectralValuesPanelId) InvalidateSpectralSlot(slot);
            if (slot.AlgorithmId == CustomFrequencyInspectionPanelId) InvalidateSpectralSlot(slot);
            if (slot.AlgorithmId is "psd" or "rbp") CancelTopomapRequest(slot);
            TryCancelStandaloneRequest(slot, scientificBlock);
            var blocked = slot.IsSleepStaging ? SleepStagingIdentityBlockReason : scientificBlock;
            slot.Binding?.DetachRun();
            slot.AnalysisPreparationText = blocked ?? "参数已改变，等待自动分析。";
            if (slot.IsSleepStaging)
            {
                CancelSleepStagingRequest();
                SleepStagingAnalysis.Clear(slot.AnalysisPreparationText);
            }
            slot.ConfigurationRevision++;
            slot.ClearComputedWindowRange();
            slot.IsStale = true;
            slot.ApplyPresentation(null);
            if (blocked is not null || analysisLifetime.IsCancellationRequested)
            {
                pendingAnalysisRefreshes.Remove(slot);
                continue;
            }
            pendingAnalysisRefreshes[slot] = slot.ConfigurationRevision;
            shouldSchedule = true;
        }
        RaiseAnalysisPropertiesChanged();
        if (!shouldSchedule) return;
        analysisUpdater.Schedule(TimeSpan.FromMilliseconds(300), async token =>
        {
            token.ThrowIfCancellationRequested();
            // Session members share one input snapshot; only independent panels prepare individually.
            var sessionRefresh = RefreshPendingSessionAsync();
            var snapshots = pendingAnalysisRefreshes
                .Where(entry => !entry.Key.IsClosed && entry.Value == entry.Key.ConfigurationRevision)
                .Select(entry => (Slot: entry.Key, Revision: entry.Value))
                .ToArray();
            foreach (var closedOrStale in pendingAnalysisRefreshes
                .Where(entry => entry.Key.IsClosed || entry.Value != entry.Key.ConfigurationRevision)
                .Select(entry => entry.Key)
                .ToArray())
            {
                pendingAnalysisRefreshes.Remove(closedOrStale);
            }
            var pending = snapshots.Select(async entry =>
            {
                try { await PrepareSlotAsync(entry.Slot, token); }
                catch (Exception exception) when (!token.IsCancellationRequested) { ReportCommandError(exception); }
                finally
                {
                    if (!token.IsCancellationRequested &&
                        pendingAnalysisRefreshes.TryGetValue(entry.Slot, out var current) &&
                        current == entry.Revision)
                    {
                        pendingAnalysisRefreshes.Remove(entry.Slot);
                    }
                }
            });
            await Task.WhenAll(pending.Append(sessionRefresh));
        });
    }
}
