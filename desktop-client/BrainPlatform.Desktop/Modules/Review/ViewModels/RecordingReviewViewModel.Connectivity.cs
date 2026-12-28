using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;
using System.ComponentModel;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal const string ConnectivityPanelId = "connectivity";


    public ConnectivityReviewAnalysisViewModel ConnectivityAnalysis { get; } = new();
    public ICommand OpenConnectivityAnalysisCommand { get; private set; } = null!;
    public ICommand RunConnectivityAnalysisCommand { get; private set; } = null!;
    public bool IsConnectivityAnalysisPanelOpen => ActiveAnalysisPanelKind == ReviewAnalysisPanelKind.Connectivity;

    private void InitializeConnectivityAnalysis()
    {
        OpenConnectivityAnalysisCommand =
            new AsyncRelayCommand(() => OpenAnalysisAsync(ConnectivityPanelId), ReportCommandError);
        RunConnectivityAnalysisCommand = new AsyncRelayCommand(async () =>
        {
            if (GetOpenSlot(ConnectivityPanelId) is { } slot && !slot.IsClosed)
                await RefreshConnectivitySlotAsync(slot, debounce: false, forceRefresh: true);
        }, ReportCommandError);
        ConnectivityAnalysis.PropertyChanged += OnConnectivityAnalysisPropertyChanged;
    }

    private void OnConnectivityAnalysisPropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (LinkCoordinator.IsProgrammaticSyncActive || GetOpenSlot(ConnectivityPanelId) is not { } slot || slot.IsClosed) return;
        if (e.PropertyName == nameof(ConnectivityReviewAnalysisViewModel.SelectedBand))
            ReleaseEditedLink(slot);
        if (e.PropertyName is nameof(ConnectivityReviewAnalysisViewModel.SelectedMetric) or
            nameof(ConnectivityReviewAnalysisViewModel.SelectedBand) or
            nameof(ConnectivityReviewAnalysisViewModel.SelectedWindowSeconds))
        {
            _ = RefreshConnectivitySlotAsync(slot, debounce: true);
        }
    }

    private void ClearConnectivitySlot(ReviewAnalysisCardViewModel slot)
    {
        CancelConnectivityRequest();
        ConnectivityAnalysis.Clear("功能连接面板已关闭。");
        slot.ClearComputedWindowRange();
        slot.AnalysisPreparationText = string.Empty;
    }

    private void CancelConnectivityRequest(string? pendingMessage = null)
    {
        SolverLane(ConnectivityPanelId).Cancel();
        MarkConnectivityPending(pendingMessage);
    }

    private void MarkConnectivityPending(string? pendingMessage)
    {
        if (!string.IsNullOrEmpty(pendingMessage))
            ConnectivityAnalysis.SetLoadingStatus(pendingMessage);
    }

    internal Task RefreshConnectivitySlotAsync(
        ReviewAnalysisCardViewModel slot,
        bool debounce = false,
        bool playbackAdvance = false,
        CancellationToken externalToken = default,
        bool forceRefresh = false)
    {
        if (!CanScheduleWindow(slot, ConnectivityPanelId, playbackAdvance, forceRefresh)) return Task.CompletedTask;
        if (analysisAlgorithmClient is not IConnectivityClient client)
        {
            ConnectivityAnalysis.Clear("当前客户端未配置功能连接计算服务。");
            slot.AnalysisPreparationText = "当前客户端未配置功能连接计算服务。";
            slot.ReportDispatchFailure(slot.AnalysisPreparationText);
            RaiseActiveSlotPreparationIfSame(slot);
            return Task.CompletedTask;
        }

        return ScheduleWindowAsync(slot, debounce, forceRefresh, externalToken, message => ConnectivityAnalysis.Clear(message), ComputeAsync);

        async Task ComputeAsync(CancellationToken token)
        {
            MarkConnectivityPending("正在计算当前窗口功能连接…");
            using var loading = slot.BeginLoading("正在计算功能连接…");

            try
            {
                if (debounce) await Task.Delay(140, token);
                token.ThrowIfCancellationRequested();

                slot.AnalysisPreparationText = "正在计算功能连接…";
                RaiseActiveSlotPreparationIfSame(slot);

                var recorded = analysisRecording ?? await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
                token.ThrowIfCancellationRequested();

                var montage = ResolveRequiredAnalysisMontage(recorded);

                var (startSeconds, _, windowSeconds) = BeginCenteredWindow(slot);
                var prepPayload = Preprocessing.BuildPayload(allowArtifactRemoval: true);
                var request = new ConnectivityWindowRequest(
                    StartSeconds: startSeconds,
                    WindowSeconds: windowSeconds,
                    Metric: ConnectivityAnalysis.SelectedMetric,
                    Band: ConnectivityAnalysis.SelectedBand,
                    MontageId: montage?.Id,
                    Preprocessing: prepPayload,
                    LowHz: 1.0d,
                    HighHz: 50.0d,
                    NotchHz: 50.0d);

                var response = await client.ComputeConnectivityWindowAsync(recorded.Id, request, token).WaitAsync(token);
                if (token.IsCancellationRequested || slot.IsClosed)
                    return;

                ConnectivityAnalysis.ApplyResponse(response, TimeDisplay);
                slot.IsStale = false;
                slot.SetExecutionSnapshot(ExecutionSnapshotParser.TryExtractFromProvenance(response.Provenance));
                RememberLinkResult(ConnectivityPanelId, slot, response.ActualStartSeconds, response.ActualEndSeconds);
                slot.AnalysisPreparationText = string.Empty;
                RaiseActiveSlotPreparationIfSame(slot);
            }
            catch (OperationCanceledException) when (token.IsCancellationRequested) { }
            catch (Exception ex)
            {
                if (slot.IsClosed || token.IsCancellationRequested) return;
                slot.ReportDispatchFailure(ex);
                ConnectivityAnalysis.Clear($"功能连接不可用：{ex.Message}");
                slot.ClearComputedWindowRange();
                slot.AnalysisPreparationText = $"功能连接不可用：{ex.Message}";
                RaiseActiveSlotPreparationIfSame(slot);
            }
        }
    }
}
