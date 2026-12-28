using System.ComponentModel;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal const string PacPanelId = "pac";


    public PacReviewAnalysisViewModel PacAnalysis { get; } = new();
    public ICommand OpenPacAnalysisCommand { get; private set; } = null!;
    public ICommand RunPacAnalysisCommand { get; private set; } = null!;
    public bool IsPacAnalysisPanelOpen => ActiveAnalysisPanelKind == ReviewAnalysisPanelKind.Pac;

    private void InitializePacAnalysis()
    {
        OpenPacAnalysisCommand =
            new AsyncRelayCommand(() => OpenAnalysisAsync(PacPanelId), ReportCommandError);
        RunPacAnalysisCommand = new AsyncRelayCommand(async () =>
        {
            if (GetOpenSlot(PacPanelId) is { } slot && !slot.IsClosed)
                await RefreshPacSlotAsync(slot, debounce: false, forceRefresh: true);
        }, ReportCommandError);
        PacAnalysis.PropertyChanged += OnPacAnalysisPropertyChanged;
    }

    private void OnPacAnalysisPropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (LinkCoordinator.IsProgrammaticSyncActive || PacAnalysis.IsUpdatingChannels || GetOpenSlot(PacPanelId) is not { } slot || slot.IsClosed) return;
        if (e.PropertyName == nameof(PacReviewAnalysisViewModel.SelectedChannel))
            ReleaseEditedLink(slot, channel: true);
        if (e.PropertyName == nameof(PacReviewAnalysisViewModel.SelectedChannel) &&
            PacAnalysis.ActiveChannelResult is { } active &&
            string.Equals(active.Channel, PacAnalysis.SelectedChannel, StringComparison.OrdinalIgnoreCase))
            return;
        if (e.PropertyName is nameof(PacReviewAnalysisViewModel.SelectedWindowSeconds) or
            nameof(PacReviewAnalysisViewModel.SelectedSurrogateCount) or
            nameof(PacReviewAnalysisViewModel.SelectedChannel))
            _ = RefreshPacSlotAsync(slot, debounce: true);
        else if (e.PropertyName == nameof(PacReviewAnalysisViewModel.FollowCursor))
            SyncFollowCursorFromViewModel(slot, PacAnalysis.FollowCursor);
    }

    private void ClearPacSlot(ReviewAnalysisCardViewModel slot)
    {
        CancelPacRequest();
        PacAnalysis.Clear("PAC 相位—幅值耦合面板已关闭。");
        ResetFollowCursorOnSlotClear(PacPanelId);
        slot.ClearComputedWindowRange();
        slot.AnalysisPreparationText = string.Empty;
    }

    private void CancelPacRequest(string? pendingMessage = null)
    {
        SolverLane(PacPanelId).Cancel();
        MarkPacPending(pendingMessage);
    }

    private void MarkPacPending(string? pendingMessage)
    {
        if (!string.IsNullOrEmpty(pendingMessage))
            PacAnalysis.SetLoadingStatus(pendingMessage);
    }

    internal Task RefreshPacSlotAsync(
        ReviewAnalysisCardViewModel slot,
        bool debounce = false,
        bool playbackAdvance = false,
        bool forceRefresh = false,
        CancellationToken externalToken = default)
    {
        if (!CanScheduleWindow(slot, PacPanelId, playbackAdvance, forceRefresh)) return Task.CompletedTask;
        if (analysisAlgorithmClient is not IPacClient client)
        {
            PacAnalysis.Clear("当前客户端未配置 PAC 计算服务。");
            slot.AnalysisPreparationText = "当前客户端未配置 PAC 服务。";
            slot.ReportDispatchFailure(slot.AnalysisPreparationText);
            RaiseActiveSlotPreparationIfSame(slot);
            return Task.CompletedTask;
        }

        return ScheduleWindowAsync(slot, debounce, forceRefresh, externalToken, message => PacAnalysis.Clear(message), ComputeAsync);

        async Task ComputeAsync(CancellationToken token)
        {
            MarkPacPending("正在计算 Tort MI 与循环移位 Surrogate…");
            using var loading = slot.BeginLoading("正在计算 PAC 相位耦合…");

            try
            {
                if (debounce) await Task.Delay(160, token);
                token.ThrowIfCancellationRequested();

                slot.AnalysisPreparationText = "正在计算 PAC 相位—幅值耦合…";
                RaiseActiveSlotPreparationIfSame(slot);

                var recorded = analysisRecording ?? await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
                token.ThrowIfCancellationRequested();

                var montage = ResolveRequiredAnalysisMontage(recorded);

                PacAnalysis.PrepareForMontage(montage?.Id);
                var (startSeconds, _, windowSeconds) = BeginCenteredWindow(slot);
                IReadOnlyList<string>? targetChannels = string.IsNullOrWhiteSpace(PacAnalysis.SelectedChannel)
                    ? null
                    : [PacAnalysis.SelectedChannel];

                var request = new PacAnalyzeRequest(
                    StartSeconds: startSeconds,
                    WindowSeconds: windowSeconds,
                    Channels: targetChannels,
                    SurrogateCount: PacAnalysis.SelectedSurrogateCount,
                    MontageId: montage?.Id,
                    Preprocessing: Preprocessing.BuildPayload(allowArtifactRemoval: true),
                    LowHz: 1.0d,
                    HighHz: 50.0d,
                    NotchHz: 50.0d);

                var response = await client.ComputePacAsync(recorded.Id, request, token).WaitAsync(token);
                if (token.IsCancellationRequested || slot.IsClosed) return;

                using (LinkCoordinator.BeginProgrammaticSync()) PacAnalysis.ApplyResponse(response);
                // An all-channel request selects its first displayed channel only after the response.
                if (targetChannels is null) slot.RequestedInputs = CaptureWindowInputs(slot);
                slot.IsStale = false;
                slot.SetExecutionSnapshot(ExecutionSnapshotParser.TryExtractFromProvenance(response.Provenance));
                RememberLinkResult(PacPanelId, slot, response.StartSeconds, response.EndSeconds);
                slot.AnalysisPreparationText = $"PAC 就绪 ({response.StartSeconds:F1}–{response.EndSeconds:F1}s)";
                RaiseActiveSlotPreparationIfSame(slot);
            }
            catch (OperationCanceledException) when (token.IsCancellationRequested) { }
            catch (Exception ex)
            {
                if (!token.IsCancellationRequested && !slot.IsClosed)
                {
                    slot.ReportDispatchFailure(ex);
                    PacAnalysis.SetCalculationError($"PAC 计算失败：{ex.Message}");
                    slot.ClearComputedWindowRange();
                    slot.AnalysisPreparationText = "PAC 计算不可用";
                    RaiseActiveSlotPreparationIfSame(slot);
                }
            }
        }
    }
}
