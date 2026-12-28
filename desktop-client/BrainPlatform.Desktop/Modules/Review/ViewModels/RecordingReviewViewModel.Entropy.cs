using System.ComponentModel;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal const string EntropyPanelId = "entropy";


    public EntropyReviewAnalysisViewModel EntropyAnalysis { get; } = new();
    public ICommand OpenEntropyAnalysisCommand { get; private set; } = null!;
    public ICommand RunEntropyAnalysisCommand { get; private set; } = null!;
    public bool IsEntropyAnalysisPanelOpen => ActiveAnalysisPanelKind == ReviewAnalysisPanelKind.Entropy;

    private void InitializeEntropyAnalysis()
    {
        OpenEntropyAnalysisCommand =
            new AsyncRelayCommand(() => OpenAnalysisAsync(EntropyPanelId), ReportCommandError);
        RunEntropyAnalysisCommand = new AsyncRelayCommand(async () =>
        {
            if (GetOpenSlot(EntropyPanelId) is { } slot && !slot.IsClosed)
                await RefreshEntropySlotAsync(slot, debounce: false, forceRefresh: true);
        }, ReportCommandError);
        EntropyAnalysis.PropertyChanged += OnEntropyAnalysisPropertyChanged;
    }

    private void OnEntropyAnalysisPropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (LinkCoordinator.IsProgrammaticSyncActive || GetOpenSlot(EntropyPanelId) is not { } slot || slot.IsClosed) return;
        if (e.PropertyName == nameof(EntropyReviewAnalysisViewModel.SelectedChannel) &&
            !EntropyAnalysis.IsUpdatingChannels && !string.IsNullOrWhiteSpace(EntropyAnalysis.SelectedChannel))
        {
            ReleaseEditedLink(slot, channel: true);
            if (IsPlaying || isTimelineDragging) LinkDispatch.Defer(slot.AlgorithmId);
            else _ = NotifyLinkSourceChangedAsync(slot.AlgorithmId);
            return;
        }
        if (e.PropertyName == nameof(EntropyReviewAnalysisViewModel.SelectedWindowSeconds))
            _ = RefreshEntropySlotAsync(slot, debounce: true);
        else if (e.PropertyName == nameof(EntropyReviewAnalysisViewModel.FollowCursor))
            SyncFollowCursorFromViewModel(slot, EntropyAnalysis.FollowCursor);
    }

    private void ClearEntropySlot(ReviewAnalysisCardViewModel slot)
    {
        CancelEntropyRequest();
        EntropyAnalysis.Clear("熵值与复杂度面板已关闭。");
        ResetFollowCursorOnSlotClear(EntropyPanelId);
        slot.ClearComputedWindowRange();
        slot.AnalysisPreparationText = string.Empty;
    }

    private void CancelEntropyRequest(string? pendingMessage = null)
    {
        SolverLane(EntropyPanelId).Cancel();
        MarkEntropyPending(pendingMessage);
    }

    private void MarkEntropyPending(string? pendingMessage)
    {
        if (!string.IsNullOrEmpty(pendingMessage))
            EntropyAnalysis.MarkStale(pendingMessage);
    }

    internal Task RefreshEntropySlotAsync(
        ReviewAnalysisCardViewModel slot,
        bool debounce = false,
        bool playbackAdvance = false,
        bool forceRefresh = false,
        CancellationToken externalToken = default)
    {
        if (!CanScheduleWindow(slot, EntropyPanelId, playbackAdvance, forceRefresh)) return Task.CompletedTask;
        if (analysisAlgorithmClient is not IEntropyClient client)
        {
            EntropyAnalysis.Clear("当前客户端未配置熵值复杂度计算服务。");
            slot.AnalysisPreparationText = "当前客户端未配置熵值计算服务。";
            slot.ReportDispatchFailure(slot.AnalysisPreparationText);
            RaiseActiveSlotPreparationIfSame(slot);
            return Task.CompletedTask;
        }

        return ScheduleWindowAsync(slot, debounce, forceRefresh, externalToken, message => EntropyAnalysis.Clear(message), ComputeAsync);

        async Task ComputeAsync(CancellationToken token)
        {
            MarkEntropyPending("正在计算归一化排列熵与频谱熵…");
            using var loading = slot.BeginLoading("正在计算熵值复杂度…");

            try
            {
                if (debounce) await Task.Delay(160, token);
                token.ThrowIfCancellationRequested();

                slot.AnalysisPreparationText = "正在计算熵值复杂度地图…";
                RaiseActiveSlotPreparationIfSame(slot);

                var recorded = analysisRecording ?? await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
                token.ThrowIfCancellationRequested();

                var montage = ResolveRequiredAnalysisMontage(recorded);

                var (startSeconds, endSeconds, windowSeconds) = BeginCenteredWindow(slot);

                var request = new EntropyAnalyzeRequest(
                    StartSeconds: startSeconds,
                    WindowSeconds: windowSeconds,
                    MontageId: montage?.Id,
                    Preprocessing: Preprocessing.BuildPayload(allowArtifactRemoval: true),
                    LowHz: 1.0d,
                    HighHz: 50.0d,
                    NotchHz: 50.0d);

                var response = await client.ComputeEntropyAsync(recorded.Id, request, token).WaitAsync(token);
                if (token.IsCancellationRequested || slot.IsClosed) return;

                using (LinkCoordinator.BeginProgrammaticSync()) EntropyAnalysis.ApplyResponse(response, endSeconds);
                slot.IsStale = false;
                slot.SetExecutionSnapshot(ExecutionSnapshotParser.TryExtractFromProvenance(response.Provenance));
                RememberLinkResult(EntropyPanelId, slot, response.StartSeconds, response.EndSeconds);
                slot.AnalysisPreparationText = $"PE / SE 已就绪 ({response.StartSeconds:F1}–{response.EndSeconds:F1}s)";
                RaiseActiveSlotPreparationIfSame(slot);
            }
            catch (OperationCanceledException) when (token.IsCancellationRequested) { }
            catch (Exception ex)
            {
                if (!token.IsCancellationRequested && !slot.IsClosed)
                {
                    slot.ReportDispatchFailure(ex);
                    EntropyAnalysis.Clear($"熵值计算失败：{ex.Message}");
                    slot.ClearComputedWindowRange();
                    slot.AnalysisPreparationText = "熵值计算不可用";
                    RaiseActiveSlotPreparationIfSame(slot);
                }
            }
        }
    }
}
