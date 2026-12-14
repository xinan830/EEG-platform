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

    private sealed record PendingDynamicConnectivityRefresh(
        ReviewAnalysisCardViewModel Slot,
        bool Debounce,
        bool ForceRefresh,
        CancellationToken ExternalToken);

    private CancellationTokenSource? dynConnCancellation;
    private long dynConnRevision;
    private PendingDynamicConnectivityRefresh? dynConnPendingRefresh;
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
        if (GetOpenSlot(DynamicConnectivityPanelId) is not { } slot || slot.IsClosed) return;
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
        if (ReferenceEquals(dynConnPendingRefresh?.Slot, slot)) dynConnPendingRefresh = null;
        DynamicConnectivityAnalysis.Clear("动态功能连接状态面板已关闭。");
        slot.AnalysisPreparationText = string.Empty;
    }

    private void CancelDynamicConnectivityRequest(string? pendingMessage = null)
    {
        Interlocked.Increment(ref dynConnRevision);
        if (DynamicConnectivityAnalysis.HasData)
            DynamicConnectivityAnalysis.MarkStale(pendingMessage ?? "分析输入已失效，等待重新计算…");
        dynConnCancellation?.Cancel();
        dynConnPendingRefresh = null;
        if (!string.IsNullOrEmpty(pendingMessage))
            DynamicConnectivityAnalysis.SetLoadingStatus(pendingMessage);
    }

    internal async Task RefreshDynamicConnectivitySlotAsync(
        ReviewAnalysisCardViewModel slot,
        bool debounce = false,
        bool forceRefresh = false,
        CancellationToken externalToken = default)
    {
        if (slot.IsClosed || slot.AlgorithmId != DynamicConnectivityPanelId) return;

        if (analysisAlgorithmClient is not IDynamicConnectivityClient client)
        {
            DynamicConnectivityAnalysis.Clear("当前客户端未配置动态连接状态服务。");
            slot.AnalysisPreparationText = "当前客户端未配置动态连接服务。";
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (Preprocessing.AreScientificInputsBlocked)
        {
            CancelDynamicConnectivityRequest();
            var blocked = Preprocessing.HasUnsavedChannelIdentities ? "通道身份尚未保存，分析已暂停。" : Preprocessing.ReferenceStatusText;
            DynamicConnectivityAnalysis.Clear(blocked);
            slot.AnalysisPreparationText = blocked;
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (dynConnCancellation is not null)
        {
            var mergedForce = forceRefresh || (dynConnPendingRefresh?.ForceRefresh ?? false);
            var mergedDebounce = debounce && !(forceRefresh || (dynConnPendingRefresh is { Debounce: false }));
            dynConnPendingRefresh = new(slot, mergedDebounce, mergedForce, externalToken);
            Interlocked.Increment(ref dynConnRevision);
            if (DynamicConnectivityAnalysis.HasData)
                DynamicConnectivityAnalysis.MarkStale("参数或输入已变更，正在重新计算…");
            dynConnCancellation.Cancel();
            return;
        }

        var canReuseCurrentResult = DynamicConnectivityAnalysis.HasData && !DynamicConnectivityAnalysis.IsStale;
        CancelDynamicConnectivityRequest("正在计算滑窗连接矩阵与状态聚类…");
        var revision = Volatile.Read(ref dynConnRevision);
        var cts = CancellationTokenSource.CreateLinkedTokenSource(analysisLifetime.Token, externalToken);
        dynConnCancellation = cts;
        var token = cts.Token;

        try
        {
            if (debounce) await Task.Delay(180, token);
            token.ThrowIfCancellationRequested();

            slot.AnalysisPreparationText = "正在计算动态连接状态…";
            RaiseActiveSlotPreparationIfSame(slot);

            var recorded = analysisRecording ?? await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
            token.ThrowIfCancellationRequested();

            var selection = montageSelection.Capture();
            var montage = ResolveAnalysisMontage(recorded, selection.SelectedMontage);
            if (selection.SelectedMontage is not null && montage is null)
                throw new ReviewInputMappingException("montage_snapshot_unavailable",
                    "后端没有当前导联快照，不能沿用旧导联结果。", "montage");

            double startSeconds = 0.0d;
            double? endSeconds = null;
            if (DynamicConnectivityAnalysis.SelectedIntervalSeconds > 0 && DurationSeconds > DynamicConnectivityAnalysis.SelectedIntervalSeconds)
            {
                var span = DynamicConnectivityAnalysis.SelectedIntervalSeconds;
                startSeconds = Math.Clamp(PositionSeconds - span * 0.5d, 0d, Math.Max(0d, DurationSeconds - span));
                endSeconds = startSeconds + span;
            }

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
            if (!forceRefresh && canReuseCurrentResult && string.Equals(reqKey, lastDynConnRequestKey, StringComparison.Ordinal))
            {
                DynamicConnectivityAnalysis.MarkCurrent("动态连接状态就绪");
                slot.AnalysisPreparationText = "动态连接状态就绪";
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }

            if (DynamicConnectivityAnalysis.HasData)
                DynamicConnectivityAnalysis.MarkStale("正在计算滑窗连接矩阵与状态聚类…");

            var response = await client.ComputeDynamicConnectivityStatesAsync(recorded.Id, request, token);
            if (token.IsCancellationRequested || revision != Volatile.Read(ref dynConnRevision) || slot.IsClosed) return;

            lastDynConnRequestKey = reqKey;
            DynamicConnectivityAnalysis.CursorSeconds = PositionSeconds;
            DynamicConnectivityAnalysis.ApplyResponse(response);
            slot.AnalysisPreparationText = $"K={response.StateCount} · ARI={response.Stability.MeanAri:F2}";
            RaiseActiveSlotPreparationIfSame(slot);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception ex)
        {
            if (revision == Volatile.Read(ref dynConnRevision) && !slot.IsClosed)
            {
                DynamicConnectivityAnalysis.Clear($"动态连接计算失败：{ex.Message}");
                slot.AnalysisPreparationText = "动态连接不可用";
                RaiseActiveSlotPreparationIfSame(slot);
            }
        }
        finally
        {
            if (ReferenceEquals(dynConnCancellation, cts)) dynConnCancellation = null;
            cts.Dispose();
            if (dynConnPendingRefresh is { Slot.IsClosed: false } pending && !analysisLifetime.IsCancellationRequested)
            {
                dynConnPendingRefresh = null;
                _ = RefreshDynamicConnectivitySlotAsync(
                    pending.Slot, pending.Debounce, pending.ForceRefresh, pending.ExternalToken);
            }
        }
    }
}
