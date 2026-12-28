using System.ComponentModel;
using System.Text.Json;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal const string DynamicConnectivityPanelId = "dynamic_connectivity";

    private string? lastDynConnRequestKey;

    public DynamicConnectivityReviewViewModel DynamicConnectivityAnalysis { get; } = new();
    public ICommand OpenDynamicConnectivityAnalysisCommand { get; private set; } = null!;
    public ICommand RunDynamicConnectivityAnalysisCommand { get; private set; } = null!;
    public bool IsDynamicConnectivityAnalysisPanelOpen => ActiveAnalysisPanelKind == ReviewAnalysisPanelKind.DynamicConnectivity;

    private void InitializeDynamicConnectivityAnalysis()
    {
        OpenDynamicConnectivityAnalysisCommand =
            new AsyncRelayCommand(() => OpenAnalysisAsync(DynamicConnectivityPanelId), ReportCommandError);
        RunDynamicConnectivityAnalysisCommand = new AsyncRelayCommand(async () =>
        {
            if (GetOpenSlot(DynamicConnectivityPanelId) is { } slot && !slot.IsClosed)
                await RefreshDynamicConnectivitySlotAsync(slot, debounce: false, forceRefresh: true);
        }, ReportCommandError);
        DynamicConnectivityAnalysis.PropertyChanged += OnDynamicConnectivityPropertyChanged;
    }

    private void OnDynamicConnectivityPropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (LinkCoordinator.IsProgrammaticSyncActive || GetOpenSlot(DynamicConnectivityPanelId) is not { } slot || slot.IsClosed) return;
        if (e.PropertyName == nameof(DynamicConnectivityReviewViewModel.SelectedBand))
            ReleaseEditedLink(slot);
        if (e.PropertyName is nameof(DynamicConnectivityReviewViewModel.SelectedMetric) or
            nameof(DynamicConnectivityReviewViewModel.SelectedBand) or
            nameof(DynamicConnectivityReviewViewModel.SelectedIntervalSeconds) or
            nameof(DynamicConnectivityReviewViewModel.SelectedWindowSeconds) or
            nameof(DynamicConnectivityReviewViewModel.SelectedStepSeconds) or
            nameof(DynamicConnectivityReviewViewModel.SelectedStateCount) or
            nameof(DynamicConnectivityReviewViewModel.StandardizeEdges) or
            nameof(DynamicConnectivityReviewViewModel.RandomSeed))
        {
            DynamicConnectivityAnalysis.MarkStale("参数已变更，等待重新计算…");
            _ = RefreshDynamicConnectivitySlotAsync(slot, debounce: true);
        }
    }

    private void ClearDynamicConnectivitySlot(ReviewAnalysisCardViewModel slot)
    {
        CancelDynamicConnectivityRequest();
        lastDynConnRequestKey = null;
        DynamicConnectivityAnalysis.Clear("动态功能连接状态面板已关闭。");
        slot.ClearComputedWindowRange();
        slot.AnalysisPreparationText = string.Empty;
    }

    private void CancelDynamicConnectivityRequest(string? pendingMessage = null)
    {
        SolverLane(DynamicConnectivityPanelId).Cancel();
        MarkDynamicConnectivityPending(pendingMessage);
    }

    private void MarkDynamicConnectivityPending(string? pendingMessage)
    {
        if (DynamicConnectivityAnalysis.HasData)
            DynamicConnectivityAnalysis.MarkStale(pendingMessage ?? "分析输入已失效，等待重新计算…");
        if (!string.IsNullOrEmpty(pendingMessage))
            DynamicConnectivityAnalysis.SetLoadingStatus(pendingMessage);
    }

    internal Task RefreshDynamicConnectivitySlotAsync(
        ReviewAnalysisCardViewModel slot,
        bool debounce = false,
        bool forceRefresh = false,
        CancellationToken externalToken = default)
    {
        if (!CanScheduleWindow(slot, DynamicConnectivityPanelId, false, forceRefresh)) return Task.CompletedTask;
        if (analysisAlgorithmClient is not IDynamicConnectivityClient client)
        {
            DynamicConnectivityAnalysis.Clear("当前客户端未配置动态连接状态服务。");
            slot.AnalysisPreparationText = "当前客户端未配置动态连接服务。";
            slot.ReportDispatchFailure(slot.AnalysisPreparationText);
            RaiseActiveSlotPreparationIfSame(slot);
            return Task.CompletedTask;
        }

        var previousWindow = slot.CompletedWindow;
        return ScheduleWindowAsync(slot, debounce, forceRefresh, externalToken, message => DynamicConnectivityAnalysis.Clear(message), ComputeAsync);

        async Task ComputeAsync(CancellationToken token)
        {
            var canReuseCurrentResult = DynamicConnectivityAnalysis.HasData && !DynamicConnectivityAnalysis.IsStale;
            MarkDynamicConnectivityPending("正在计算滑窗连接矩阵与状态聚类…");
            using var loading = slot.BeginLoading("正在计算动态连接状态…");

            try
            {
                if (debounce) await Task.Delay(180, token);
                token.ThrowIfCancellationRequested();

                slot.AnalysisPreparationText = "正在计算动态连接状态…";
                RaiseActiveSlotPreparationIfSame(slot);

                var recorded = analysisRecording ?? await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
                token.ThrowIfCancellationRequested();

                var montage = ResolveRequiredAnalysisMontage(recorded);

                var (startSeconds, endSeconds) = BeginStateInterval(slot);

                var request = new DynamicConnectivityStatesRequest(
                    StartSeconds: startSeconds,
                    EndSeconds: endSeconds,
                    Metric: DynamicConnectivityAnalysis.SelectedMetric,
                    Band: DynamicConnectivityAnalysis.SelectedBand,
                    WindowSeconds: DynamicConnectivityAnalysis.SelectedWindowSeconds,
                    StepSeconds: DynamicConnectivityAnalysis.SelectedStepSeconds,
                    StateCount: DynamicConnectivityAnalysis.SelectedStateCount,
                    StandardizeEdges: DynamicConnectivityAnalysis.StandardizeEdges,
                    RandomSeed: DynamicConnectivityAnalysis.RandomSeed,
                    MontageId: montage?.Id,
                    Preprocessing: Preprocessing.BuildPayload(allowArtifactRemoval: true),
                    LowHz: 1.0d,
                    HighHz: 50.0d,
                    NotchHz: 50.0d);

                var reqKey = $"{recorded.Id}|{JsonSerializer.Serialize(request)}";
                if (!forceRefresh && previousWindow is not null && canReuseCurrentResult && string.Equals(reqKey, lastDynConnRequestKey, StringComparison.Ordinal))
                {
                    DynamicConnectivityAnalysis.MarkCurrent("动态连接状态就绪");
                    slot.SetComputedWindowRange(previousWindow.StartSeconds, previousWindow.EndSeconds, PositionSeconds);
                    slot.AnalysisPreparationText = "动态连接状态就绪";
                    RaiseActiveSlotPreparationIfSame(slot);
                    return;
                }

                if (DynamicConnectivityAnalysis.HasData)
                    DynamicConnectivityAnalysis.MarkStale("正在计算滑窗连接矩阵与状态聚类…");

                var response = await client.ComputeDynamicConnectivityStatesAsync(recorded.Id, request, token).WaitAsync(token);
                if (token.IsCancellationRequested || slot.IsClosed) return;

                lastDynConnRequestKey = reqKey;
                DynamicConnectivityAnalysis.CursorSeconds = PositionSeconds;
                DynamicConnectivityAnalysis.ApplyResponse(response);
                slot.IsStale = false;
                slot.SetExecutionSnapshot(ExecutionSnapshotParser.TryExtractFromProvenance(response.Provenance));
                RememberLinkResult(DynamicConnectivityPanelId, slot, response.ActualStartSeconds, response.ActualEndSeconds);
                slot.AnalysisPreparationText = $"K={response.StateCount} · ARI={response.Stability.MeanAri:F2}";
                RaiseActiveSlotPreparationIfSame(slot);
            }
            catch (OperationCanceledException) when (token.IsCancellationRequested) { }
            catch (Exception ex)
            {
                if (!token.IsCancellationRequested && !slot.IsClosed)
                {
                    slot.ReportDispatchFailure(ex);
                    DynamicConnectivityAnalysis.Clear($"动态连接计算失败：{ex.Message}");
                    slot.ClearComputedWindowRange();
                    slot.AnalysisPreparationText = "动态连接不可用";
                    RaiseActiveSlotPreparationIfSame(slot);
                }
            }
        }
    }
}
