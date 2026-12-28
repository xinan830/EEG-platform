using System.ComponentModel;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal const string SpecparamPanelId = "specparam";


    public SpecparamReviewAnalysisViewModel SpecparamAnalysis { get; } = new();
    public ICommand OpenSpecparamAnalysisCommand { get; private set; } = null!;
    public ICommand RunSpecparamAnalysisCommand { get; private set; } = null!;
    public bool IsSpecparamAnalysisPanelOpen => ActiveAnalysisPanelKind == ReviewAnalysisPanelKind.Specparam;

    private void InitializeSpecparamAnalysis()
    {
        OpenSpecparamAnalysisCommand =
            new AsyncRelayCommand(() => OpenAnalysisAsync(SpecparamPanelId), ReportCommandError);
        RunSpecparamAnalysisCommand = new AsyncRelayCommand(async () =>
        {
            if (GetOpenSlot(SpecparamPanelId) is { } slot && !slot.IsClosed)
                await RefreshSpecparamSlotAsync(slot, debounce: false, forceRefresh: true);
        }, ReportCommandError);
        SpecparamAnalysis.PropertyChanged += OnSpecparamAnalysisPropertyChanged;
    }

    private void OnSpecparamAnalysisPropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (LinkCoordinator.IsProgrammaticSyncActive || GetOpenSlot(SpecparamPanelId) is not { } slot || slot.IsClosed) return;
        if (e.PropertyName == nameof(SpecparamReviewAnalysisViewModel.SelectedChannel) &&
            !SpecparamAnalysis.IsUpdatingChannels && !string.IsNullOrWhiteSpace(SpecparamAnalysis.SelectedChannel))
        {
            ReleaseEditedLink(slot, channel: true);
            if (IsPlaying || isTimelineDragging) LinkDispatch.Defer(slot.AlgorithmId);
            else _ = NotifyLinkSourceChangedAsync(slot.AlgorithmId);
            return;
        }
        if (e.PropertyName is nameof(SpecparamReviewAnalysisViewModel.SelectedFreqRangeId) or
            nameof(SpecparamReviewAnalysisViewModel.SelectedAperiodicMode) or
            nameof(SpecparamReviewAnalysisViewModel.SelectedWindowSeconds) or
            nameof(SpecparamReviewAnalysisViewModel.SelectedMaxPeaks))
        {
            _ = RefreshSpecparamSlotAsync(slot, debounce: true);
        }
        else if (e.PropertyName == nameof(SpecparamReviewAnalysisViewModel.FollowCursor))
        {
            SyncFollowCursorFromViewModel(slot, SpecparamAnalysis.FollowCursor);
        }
    }

    private void ClearSpecparamSlot(ReviewAnalysisCardViewModel slot)
    {
        CancelSpecparamRequest();
        SpecparamAnalysis.Clear("FOOOF 谱分解面板已关闭。");
        ResetFollowCursorOnSlotClear(SpecparamPanelId);
        slot.ClearComputedWindowRange();
        slot.AnalysisPreparationText = string.Empty;
    }

    private void CancelSpecparamRequest(string? pendingMessage = null)
    {
        SolverLane(SpecparamPanelId).Cancel();
        MarkSpecparamPending(pendingMessage);
    }

    private void MarkSpecparamPending(string? pendingMessage)
    {
        if (!string.IsNullOrEmpty(pendingMessage))
            SpecparamAnalysis.MarkStale(pendingMessage);
    }

    internal Task RefreshSpecparamSlotAsync(
        ReviewAnalysisCardViewModel slot,
        bool debounce = false,
        bool playbackAdvance = false,
        bool forceRefresh = false,
        CancellationToken externalToken = default)
    {
        if (!CanScheduleWindow(slot, SpecparamPanelId, playbackAdvance, forceRefresh)) return Task.CompletedTask;
        if (analysisAlgorithmClient is not ISpecparamClient client)
        {
            SpecparamAnalysis.Clear("当前客户端未配置 FOOOF 谱分解计算服务。");
            slot.AnalysisPreparationText = "当前客户端未配置 FOOOF 谱分解计算服务。";
            slot.ReportDispatchFailure(slot.AnalysisPreparationText);
            RaiseActiveSlotPreparationIfSame(slot);
            return Task.CompletedTask;
        }

        return ScheduleWindowAsync(slot, debounce, forceRefresh, externalToken, message => SpecparamAnalysis.Clear(message), ComputeAsync);

        async Task ComputeAsync(CancellationToken token)
        {
            MarkSpecparamPending("正在执行 Welch 谱估计与 1/f 周期分解…");
            using var loading = slot.BeginLoading("正在计算 FOOOF 谱分解…");

            try
            {
                if (debounce) await Task.Delay(160, token);
                token.ThrowIfCancellationRequested();

                slot.AnalysisPreparationText = "正在执行 FOOOF 谱分解…";
                RaiseActiveSlotPreparationIfSame(slot);

                var recorded = analysisRecording ?? await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
                token.ThrowIfCancellationRequested();

                var montage = ResolveRequiredAnalysisMontage(recorded);

                var (startSeconds, _, windowSeconds) = BeginCenteredWindow(slot);
                var (fMin, fMax) = SpecparamAnalysis.ResolveSelectedFreqBounds();

                var request = new SpecparamAnalyzeRequest(
                    StartSeconds: startSeconds,
                    WindowSeconds: windowSeconds,
                    FreqMinHz: fMin,
                    FreqMaxHz: fMax,
                    AperiodicMode: SpecparamAnalysis.SelectedAperiodicMode,
                    MaxPeaks: SpecparamAnalysis.SelectedMaxPeaks,
                    MontageId: montage?.Id,
                    Preprocessing: Preprocessing.BuildPayload(allowArtifactRemoval: true),
                    LowHz: 1.0d,
                    HighHz: 50.0d,
                    NotchHz: 50.0d);

                var response = await client.ComputeSpecparamAsync(recorded.Id, request, token).WaitAsync(token);
                if (token.IsCancellationRequested || slot.IsClosed)
                    return;

                using (LinkCoordinator.BeginProgrammaticSync()) SpecparamAnalysis.ApplyResponse(response);
                slot.IsStale = false;
                slot.SetExecutionSnapshot(ExecutionSnapshotParser.TryExtractFromProvenance(response.Provenance));
                RememberLinkResult(SpecparamPanelId, slot, response.ActualStartSeconds, response.ActualEndSeconds);
                slot.AnalysisPreparationText = string.Empty;
                RaiseActiveSlotPreparationIfSame(slot);
            }
            catch (OperationCanceledException) when (token.IsCancellationRequested) { }
            catch (Exception ex)
            {
                if (slot.IsClosed || token.IsCancellationRequested) return;
                slot.ReportDispatchFailure(ex);
                SpecparamAnalysis.Clear($"FOOOF 谱分解失败：{ex.Message}");
                slot.ClearComputedWindowRange();
                slot.AnalysisPreparationText = $"FOOOF 谱分解失败：{ex.Message}";
                RaiseActiveSlotPreparationIfSame(slot);
            }
        }
    }
}
