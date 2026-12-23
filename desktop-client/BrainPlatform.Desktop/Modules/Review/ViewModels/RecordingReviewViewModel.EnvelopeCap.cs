using System.ComponentModel;
using System.Text.Json;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal const string EnvelopeCapPanelId = "envelope_cap";

    private sealed record PendingEnvelopeCapRefresh(
        ReviewAnalysisCardViewModel Slot,
        bool Debounce,
        bool ForceRefresh,
        CancellationToken ExternalToken);

    private CancellationTokenSource? envCapCancellation;
    private long envCapRevision;
    private PendingEnvelopeCapRefresh? envCapPendingRefresh;
    private string? lastEnvCapRequestKey;

    public EnvelopeCapReviewViewModel EnvelopeCapAnalysis { get; } = new();
    public ICommand OpenEnvelopeCapAnalysisCommand { get; private set; } = null!;
    public ICommand RunEnvelopeCapAnalysisCommand { get; private set; } = null!;
    public bool IsEnvelopeCapAnalysisPanelOpen => ActiveAnalysisPanelKind == ReviewAnalysisPanelKind.EnvelopeCap;

    private void InitializeEnvelopeCapAnalysis()
    {
        OpenEnvelopeCapAnalysisCommand =
            new AsyncRelayCommand(() => OpenAnalysisAsync(EnvelopeCapPanelId), ReportCommandError);
        RunEnvelopeCapAnalysisCommand = new AsyncRelayCommand(async () =>
        {
            if (GetOpenSlot(EnvelopeCapPanelId) is { } slot && !slot.IsClosed)
                await RefreshEnvelopeCapSlotAsync(slot, debounce: false, forceRefresh: true);
        }, ReportCommandError);
        EnvelopeCapAnalysis.PropertyChanged += OnEnvelopeCapPropertyChanged;
    }

    private void OnEnvelopeCapPropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (LinkCoordinator.IsProgrammaticSyncActive || GetOpenSlot(EnvelopeCapPanelId) is not { } slot || slot.IsClosed) return;
        if (e.PropertyName == nameof(EnvelopeCapReviewViewModel.SelectedBand))
            ReleaseEditedLink(slot);
        if (e.PropertyName is nameof(EnvelopeCapReviewViewModel.SelectedBand) or
            nameof(EnvelopeCapReviewViewModel.SelectedIntervalSeconds) or
            nameof(EnvelopeCapReviewViewModel.SelectedBinMs) or
            nameof(EnvelopeCapReviewViewModel.SelectedStandardizeMode) or
            nameof(EnvelopeCapReviewViewModel.SelectedFrameSelectionMode) or
            nameof(EnvelopeCapReviewViewModel.SelectedStateCount) or
            nameof(EnvelopeCapReviewViewModel.RandomSeed))
        {
            EnvelopeCapAnalysis.MarkStale("参数已变更，等待重新计算…");
            _ = RefreshEnvelopeCapSlotAsync(slot, debounce: true);
        }
    }

    private void ClearEnvelopeCapSlot(ReviewAnalysisCardViewModel slot)
    {
        CancelEnvelopeCapRequest();
        lastEnvCapRequestKey = null;
        if (ReferenceEquals(envCapPendingRefresh?.Slot, slot)) envCapPendingRefresh = null;
        EnvelopeCapAnalysis.Clear("探索性包络共激活模式面板已关闭。");
        slot.ClearComputedWindowRange();
        slot.AnalysisPreparationText = string.Empty;
    }

    private void CancelEnvelopeCapRequest(string? pendingMessage = null)
    {
        Interlocked.Increment(ref envCapRevision);
        if (EnvelopeCapAnalysis.HasData)
            EnvelopeCapAnalysis.MarkStale(pendingMessage ?? "分析输入已失效，等待重新计算…");
        envCapCancellation?.Cancel();
        envCapPendingRefresh = null;
        if (!string.IsNullOrEmpty(pendingMessage))
            EnvelopeCapAnalysis.SetLoadingStatus(pendingMessage);
    }

    internal async Task RefreshEnvelopeCapSlotAsync(
        ReviewAnalysisCardViewModel slot,
        bool debounce = false,
        bool forceRefresh = false,
        CancellationToken externalToken = default)
    {
        if (slot.IsClosed || slot.AlgorithmId != EnvelopeCapPanelId || isTimelineDragging) return;

        var previousWindow = slot.CompletedWindow;
        slot.ClearComputedWindowRange();
        if (analysisAlgorithmClient is not IEnvelopeCapClient client)
        {
            EnvelopeCapAnalysis.Clear("当前客户端未配置包络共激活模式服务。");
            slot.AnalysisPreparationText = "当前客户端未配置包络 CAP 服务。";
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (Preprocessing.AreScientificInputsBlocked)
        {
            CancelEnvelopeCapRequest();
            var blocked = Preprocessing.HasUnsavedChannelIdentities ? "通道身份尚未保存，分析已暂停。" : Preprocessing.ReferenceStatusText;
            EnvelopeCapAnalysis.Clear(blocked);
            slot.AnalysisPreparationText = blocked;
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (envCapCancellation is not null)
        {
            var mergedForce = forceRefresh || (envCapPendingRefresh?.ForceRefresh ?? false);
            var mergedDebounce = debounce && !(forceRefresh || (envCapPendingRefresh is { Debounce: false }));
            envCapPendingRefresh = new(slot, mergedDebounce, mergedForce, externalToken);
            Interlocked.Increment(ref envCapRevision);
            if (EnvelopeCapAnalysis.HasData)
                EnvelopeCapAnalysis.MarkStale("参数或输入已变更，正在重新计算…");
            envCapCancellation.Cancel();
            return;
        }

        var canReuseCurrentResult = EnvelopeCapAnalysis.HasData && !EnvelopeCapAnalysis.IsStale;
        CancelEnvelopeCapRequest("正在提取频段 Hilbert 包络与聚类 CAP…");
        var revision = Volatile.Read(ref envCapRevision);
        var cts = CancellationTokenSource.CreateLinkedTokenSource(analysisLifetime.Token, externalToken);
        envCapCancellation = cts;
        var token = cts.Token;

        try
        {
            if (debounce) await Task.Delay(180, token);
            token.ThrowIfCancellationRequested();

            slot.AnalysisPreparationText = "正在计算包络共激活模式…";
            RaiseActiveSlotPreparationIfSame(slot);

            var recorded = analysisRecording ?? await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
            token.ThrowIfCancellationRequested();

            var montage = ResolveRequiredAnalysisMontage(recorded);

            var (startSeconds, endSeconds) = BeginStateInterval(slot);

            var request = new EnvelopeCapAnalyzeRequest(
                StartSeconds: startSeconds,
                EndSeconds: endSeconds,
                Band: EnvelopeCapAnalysis.SelectedBand,
                EnvelopeBinMs: EnvelopeCapAnalysis.SelectedBinMs,
                StandardizeMode: EnvelopeCapAnalysis.SelectedStandardizeMode,
                FrameSelectionMode: EnvelopeCapAnalysis.SelectedFrameSelectionMode,
                GfpQuantile: 0.80d,
                StateCount: EnvelopeCapAnalysis.SelectedStateCount,
                RandomSeed: EnvelopeCapAnalysis.RandomSeed,
                MontageId: montage?.Id,
                Preprocessing: Preprocessing.BuildPayload(allowArtifactRemoval: true),
                LowHz: 1.0d,
                HighHz: 50.0d,
                NotchHz: 50.0d);

            var reqKey = $"{recorded.Id}|{JsonSerializer.Serialize(request)}";
            if (!forceRefresh && previousWindow is not null && canReuseCurrentResult && string.Equals(reqKey, lastEnvCapRequestKey, StringComparison.Ordinal))
            {
                EnvelopeCapAnalysis.MarkCurrent();
                slot.SetComputedWindowRange(previousWindow.StartSeconds, previousWindow.EndSeconds, PositionSeconds);
                slot.AnalysisPreparationText = "探索性包络 CAP 就绪";
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }

            if (EnvelopeCapAnalysis.HasData)
                EnvelopeCapAnalysis.MarkStale("正在提取频段 Hilbert 包络与聚类 CAP…");

            var response = await client.AnalyzeEnvelopeCapAsync(recorded.Id, request, token);
            if (token.IsCancellationRequested || revision != Volatile.Read(ref envCapRevision) || slot.IsClosed) return;

            lastEnvCapRequestKey = reqKey;
            EnvelopeCapAnalysis.CursorSeconds = PositionSeconds;
            EnvelopeCapAnalysis.ApplyResponse(response);
            slot.IsStale = false;
            RememberLinkResult(EnvelopeCapPanelId, slot, response.ActualStartSeconds, response.ActualEndSeconds);
            slot.AnalysisPreparationText = $"K={response.StateCount} · ARI={response.Stability.MeanAri:F2}";
            RaiseActiveSlotPreparationIfSame(slot);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception ex)
        {
            if (revision == Volatile.Read(ref envCapRevision) && !slot.IsClosed)
            {
                EnvelopeCapAnalysis.Clear($"包络 CAP 计算失败：{ex.Message}");
                slot.ClearComputedWindowRange();
                slot.AnalysisPreparationText = "包络 CAP 不可用";
                RaiseActiveSlotPreparationIfSame(slot);
            }
        }
        finally
        {
            if (ReferenceEquals(envCapCancellation, cts)) envCapCancellation = null;
            cts.Dispose();
            if (envCapPendingRefresh is { Slot.IsClosed: false } pending && !analysisLifetime.IsCancellationRequested)
            {
                envCapPendingRefresh = null;
                _ = RefreshEnvelopeCapSlotAsync(
                    pending.Slot, pending.Debounce, pending.ForceRefresh, pending.ExternalToken);
            }
        }
    }
}
