using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

/// <summary>Full-recording precomputed Review lifecycle for PSD, RBP, and STFT panels.</summary>
public sealed partial class RecordingReviewViewModel
{
    private const int FullRunStructuredMaxCells = 500_000;

    private async Task AttachFullRunSlotAsync(ReviewAnalysisCardViewModel slot, AnalysisRunRequest request,
        CancellationToken cancellationToken)
    {
        var coordinator = slot.Coordinator;
        slot.ActiveRunRequest = request;
        UpdateFullRunProgressText(slot, $"正在全量计算 {coordinator.AlgorithmDisplayName}…");

        var run = await coordinator.EnsureRunAsync(request, progressRun =>
        {
            if (slot.IsClosed || cancellationToken.IsCancellationRequested) return;
            var text = progressRun.Status switch
            {
                "queued" => $"正在排队全量计算 {coordinator.AlgorithmDisplayName}…",
                "running" when progressRun.ProgressTotal is > 0 =>
                    $"正在全量计算 {coordinator.AlgorithmDisplayName}（{progressRun.ProgressCompleted}/{progressRun.ProgressTotal}）…",
                "running" => $"正在全量计算 {coordinator.AlgorithmDisplayName}…",
                "completed" => $"正在加载 {coordinator.AlgorithmDisplayName} 全量结果…",
                _ => slot.AnalysisPreparationText,
            };
            UpdateFullRunProgressText(slot, text);
        }, cancellationToken).WaitAsync(cancellationToken);

        cancellationToken.ThrowIfCancellationRequested();
        var binding = CreateSlotBinding(slot, coordinator);
        binding.AttachRun(run.RunId);
        slot.IsStale = false;
        if (ReferenceEquals(activeAnalysisSlot, slot)) RaiseAnalysisPropertiesChanged();

        try
        {
            await LoadFullRunPresentationAsync(slot, binding, run, cancellationToken);
        }
        catch
        {
            if (ReferenceEquals(binding, slot.Binding)) await DetachSlotAsync(slot);
            throw;
        }

        binding.SetPlaybackActive(playback.IsPlaying && !isTimelineDragging, playback.Snapshot.Generation);
        if (ReferenceEquals(activeAnalysisSlot, slot)) RaiseAnalysisPropertiesChanged();
    }

    private async Task LoadFullRunPresentationAsync(ReviewAnalysisCardViewModel slot, ReviewAnalysisBinding binding,
        AnalysisRunResponse run, CancellationToken cancellationToken)
    {
        var runId = run.RunId;
        var runSnapshot = ExecutionSnapshotParser.TryExtractFromProvenance(run.AnalysisProvenance);
        if (runSnapshot is not null)
            slot.SetExecutionSnapshot(runSnapshot);
        var pageProgress = new Progress<(int LoadedWindows, int TotalWindows)>(page =>
        {
            if (slot.IsClosed || cancellationToken.IsCancellationRequested) return;
            UpdateFullRunProgressText(slot,
                $"正在加载 {slot.Coordinator.AlgorithmDisplayName} 全量结果（{page.LoadedWindows}/{page.TotalWindows}）…");
        });

        switch (slot.AlgorithmId)
        {
            case "meditation_feedback" or "brainbeat_individualized" or "fatigue_index":
                var individualized = await slot.Coordinator.LoadStructuredPreviewAsync(runId, FullRunStructuredMaxCells, cancellationToken, pageProgress).WaitAsync(cancellationToken);
                cancellationToken.ThrowIfCancellationRequested();
                ResolveIndividualized(slot.AlgorithmId)!.LoadFull(individualized, PositionSeconds);
                break;
            case "cortical_hai":
                var cortical = await slot.Coordinator.LoadStructuredPreviewAsync(runId, FullRunStructuredMaxCells, cancellationToken, pageProgress).WaitAsync(cancellationToken);
                cancellationToken.ThrowIfCancellationRequested();
                CorticalHaiAnalysis.LoadFull(cortical, PositionSeconds);
                break;
            case "psd":
                var summary = await slot.Coordinator.LoadPsdSummaryAsync(runId, cancellationToken).WaitAsync(cancellationToken);
                cancellationToken.ThrowIfCancellationRequested();
                PsdAnalysis.ApplyFullRunSummary(summary);
                if (PsdAnalysis.IsWindowScopeSelected)
                    await binding.LoadAtSecondsAsync(PositionSeconds, cancellationToken);
                else if (PsdAnalysis.IsTopomapSelected)
                    slot.PendingTopomap = RefreshPsdTopomapAsync(slot);
                break;

            case "rbp":
                {
                    var structured = await slot.Coordinator.LoadStructuredPreviewAsync(
                        runId, FullRunStructuredMaxCells, cancellationToken, pageProgress).WaitAsync(cancellationToken);
                    cancellationToken.ThrowIfCancellationRequested();
                    RbpAnalysis.ApplyFullRun(runId, structured, PositionSeconds);
                    if (RbpAnalysis.IsTopomapSelected)
                        await binding.LoadAtSecondsAsync(PositionSeconds, cancellationToken);
                }
                break;

            case "stft":
                {
                    var structured = await slot.Coordinator.LoadStructuredPreviewAsync(
                        runId, FullRunStructuredMaxCells, cancellationToken, pageProgress).WaitAsync(cancellationToken);
                    cancellationToken.ThrowIfCancellationRequested();
                    StftAnalysis.ApplyFullRun(runId, structured, PositionSeconds);
                }
                break;

            case "faa" or "iapf" or "theta_beta" or "brainbeat":
                ResolveScalarViewModel(slot.AlgorithmId)!.ApplyFullRun(run, PositionSeconds);
                break;

            default:
                await binding.LoadAtSecondsAsync(PositionSeconds, cancellationToken);
                break;
        }
    }

    private void UpdateFullRunProgressText(ReviewAnalysisCardViewModel slot, string text)
    {
        slot.AnalysisPreparationText = text;
        if (ResolveScalarViewModel(slot.AlgorithmId) is { } scalar)
            scalar.SetStatus(text);
        RaiseActiveSlotPreparationIfSame(slot);
    }

    private ReviewScalarAnalysisViewModel? ResolveScalarViewModel(string algorithmId) => algorithmId switch
    {
        "faa" => FaaAnalysis,
        "iapf" => IapfAnalysis,
        "theta_beta" => ThetaBetaAnalysis,
        "brainbeat" => BrainbeatAnalysis,
        _ => null,
    };

    private bool HasFullRunPresentation(ReviewAnalysisCardViewModel slot) => slot.AlgorithmId switch
    {
        "meditation_feedback" or "brainbeat_individualized" or "fatigue_index" => ResolveIndividualized(slot.AlgorithmId)!.IsFullRun,
        "cortical_hai" => CorticalHaiAnalysis.IsFullRun,
        "psd" => PsdAnalysis.IsFullRunSummaryLoaded,
        "rbp" => RbpAnalysis.IsFullRunLoaded,
        "stft" => StftAnalysis.IsFullRunLoaded,
        "faa" or "iapf" or "theta_beta" or "brainbeat" =>
            ResolveScalarViewModel(slot.AlgorithmId)?.IsFullRunLoaded == true,
        _ => false,
    };

    private bool HandleFullRunCursorUpdate(ReviewAnalysisCardViewModel slot, double seconds, long generation,
        Action<ReviewAnalysisBinding, double, long> fallback)
    {
        if (slot.AlgorithmId == "rbp" && RbpAnalysis.IsWindowLocked) return true;
        if (slot.AlgorithmId is "psd" or "stft" && HasLockedWindow(slot.AlgorithmId)) return true;
        if (slot.Binding?.RunId is null) return false;
        switch (slot.AlgorithmId)
        {
            case "meditation_feedback" or "brainbeat_individualized" or "fatigue_index" when ResolveIndividualized(slot.AlgorithmId) is { IsFullRun: true } stateful:
                stateful.SetCursor(seconds);
                return true;
            case "cortical_hai" when CorticalHaiAnalysis.IsFullRun:
                CorticalHaiAnalysis.SetCursor(seconds);
                return true;
            case "stft" when StftAnalysis.IsFullRunLoaded:
                StftAnalysis.UpdateCursor(seconds);
                if (!IsPlaying && !isTimelineDragging && !HasLockedWindow(slot.AlgorithmId))
                    _ = NotifyLinkSourceChangedAsync(slot.AlgorithmId);
                return true;

            case "rbp" when RbpAnalysis.IsFullRunLoaded:
                RbpAnalysis.UpdateCursor(seconds);
                if (RbpAnalysis.IsTopomapSelected)
                    fallback(slot.Binding, seconds, generation);
                else if (!IsPlaying && !isTimelineDragging && !HasLockedWindow(slot.AlgorithmId))
                    _ = NotifyLinkSourceChangedAsync(slot.AlgorithmId);
                return true;

            case "psd" when PsdAnalysis.IsFullRunSummaryLoaded && PsdAnalysis.IsSummaryScopeSelected:
                return true;

            case "faa" or "iapf" or "theta_beta" or "brainbeat"
                when ResolveScalarViewModel(slot.AlgorithmId) is { IsFullRunLoaded: true } scalar:
                scalar.UpdateCursor(seconds);
                return true;

            default:
                return false;
        }
    }
}
