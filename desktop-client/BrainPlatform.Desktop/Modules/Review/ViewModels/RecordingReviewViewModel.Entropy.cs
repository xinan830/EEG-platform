using System.ComponentModel;
using System.Text.Json;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal const string EntropyPanelId = "entropy";

    private CancellationTokenSource? entropyCancellation;
    private long entropyRevision;
    private double? lastEntropyCursorSeconds;
    private EntropyPendingRefresh? entropyPendingRefresh;
    private string? lastEntropyRequestKey;

    private sealed record EntropyPendingRefresh(
        ReviewAnalysisCardViewModel Slot, bool Debounce, bool PlaybackAdvance,
        bool ForceRefresh, CancellationToken ExternalToken);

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
        if (e.PropertyName == nameof(EntropyReviewAnalysisViewModel.SelectedWindowSeconds))
            _ = RefreshEntropySlotAsync(slot, debounce: true);
        else if (e.PropertyName == nameof(EntropyReviewAnalysisViewModel.FollowCursor))
            SyncFollowCursorFromViewModel(slot, EntropyAnalysis.FollowCursor);
    }

    private void ClearEntropySlot(ReviewAnalysisCardViewModel slot)
    {
        CancelEntropyRequest();
        lastEntropyRequestKey = null;
        lastEntropyCursorSeconds = null;
        if (entropyPendingRefresh?.Slot == slot) entropyPendingRefresh = null;
        EntropyAnalysis.Clear("熵值与复杂度面板已关闭。");
        slot.ClearComputedWindowRange();
        slot.AnalysisPreparationText = string.Empty;
    }

    private void CancelEntropyRequest(string? pendingMessage = null)
    {
        Interlocked.Increment(ref entropyRevision);
        entropyCancellation?.Cancel();
        entropyPendingRefresh = null;
        if (!string.IsNullOrEmpty(pendingMessage))
            EntropyAnalysis.MarkStale(pendingMessage);
    }

    internal async Task RefreshEntropySlotAsync(
        ReviewAnalysisCardViewModel slot,
        bool debounce = false,
        bool playbackAdvance = false,
        bool forceRefresh = false,
        CancellationToken externalToken = default)
    {
        if (slot.IsClosed || slot.AlgorithmId != EntropyPanelId || isTimelineDragging) return;
        if (playbackAdvance && !forceRefresh && lastEntropyCursorSeconds is { } prev && Math.Abs(PositionSeconds - prev) < 1.0d)
            return;

        if (analysisAlgorithmClient is not IEntropyClient client)
        {
            EntropyAnalysis.Clear("当前客户端未配置熵值复杂度计算服务。");
            slot.AnalysisPreparationText = "当前客户端未配置熵值计算服务。";
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (Preprocessing.AreScientificInputsBlocked)
        {
            var blocked = Preprocessing.HasUnsavedChannelIdentities ? "通道身份尚未保存，分析已暂停。" : Preprocessing.ReferenceStatusText;
            EntropyAnalysis.Clear(blocked);
            slot.AnalysisPreparationText = blocked;
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (entropyCancellation is not null)
        {
            var previous = entropyPendingRefresh;
            entropyPendingRefresh = new EntropyPendingRefresh(
                slot,
                previous is null ? debounce : previous.Debounce && debounce,
                playbackAdvance && (previous?.PlaybackAdvance ?? true),
                forceRefresh || (previous?.ForceRefresh ?? false),
                externalToken);
            if (!playbackAdvance)
            {
                Interlocked.Increment(ref entropyRevision);
                entropyCancellation.Cancel();
            }
            return;
        }

        CancelEntropyRequest("正在计算归一化排列熵与频谱熵…");
        var revision = Volatile.Read(ref entropyRevision);
        var cts = CancellationTokenSource.CreateLinkedTokenSource(analysisLifetime.Token, externalToken);
        entropyCancellation = cts;
        var token = cts.Token;

        try
        {
            if (debounce) await Task.Delay(160, token);
            token.ThrowIfCancellationRequested();

            slot.AnalysisPreparationText = "正在计算熵值复杂度地图…";
            RaiseActiveSlotPreparationIfSame(slot);

            var recorded = analysisRecording ?? await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
            token.ThrowIfCancellationRequested();

            var montage = ResolveRequiredAnalysisMontage(recorded);

            if (DurationSeconds < 20d)
            {
                EntropyAnalysis.Clear("至少需要 20 秒录音才能产生 ≥3 个 10 秒滑窗。");
                slot.AnalysisPreparationText = "有效录音不足 20 秒。";
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }

            var (startSeconds, _, windowSeconds) = ResolveCenteredOrLockedWindow(
                EntropyPanelId, EntropyAnalysis.SelectedWindowSeconds, 20d);

            var request = new EntropyAnalyzeRequest(
                StartSeconds: startSeconds,
                WindowSeconds: windowSeconds,
                MontageId: montage?.Id,
                Preprocessing: Preprocessing.BuildPayload(allowArtifactRemoval: true),
                LowHz: 1.0d,
                HighHz: 50.0d,
                NotchHz: 50.0d);

            var reqKey = $"{recorded.Id}|{montage?.Id}|{startSeconds:F2}|{windowSeconds:F2}|{JsonSerializer.Serialize(request.Preprocessing)}";
            if (!forceRefresh && string.Equals(reqKey, lastEntropyRequestKey, StringComparison.Ordinal) && EntropyAnalysis.HasData)
            {
                slot.AnalysisPreparationText = "熵值复杂度地图就绪";
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }

            var response = await client.ComputeEntropyAsync(recorded.Id, request, token);
            if (token.IsCancellationRequested || revision != Volatile.Read(ref entropyRevision) || slot.IsClosed) return;

            lastEntropyRequestKey = reqKey;
            lastEntropyCursorSeconds = PositionSeconds;
            EntropyAnalysis.ApplyResponse(response);
            slot.IsStale = false;
            RememberLinkResult(EntropyPanelId, slot, response.StartSeconds, response.EndSeconds);
            slot.AnalysisPreparationText = $"PE / SE 已就绪 ({response.StartSeconds:F1}–{response.EndSeconds:F1}s)";
            RaiseActiveSlotPreparationIfSame(slot);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception ex)
        {
            if (revision == Volatile.Read(ref entropyRevision) && !slot.IsClosed)
            {
                EntropyAnalysis.Clear($"熵值计算失败：{ex.Message}");
                slot.AnalysisPreparationText = "熵值计算不可用";
                RaiseActiveSlotPreparationIfSame(slot);
            }
        }
        finally
        {
            if (ReferenceEquals(entropyCancellation, cts)) entropyCancellation = null;
            cts.Dispose();
            if (entropyPendingRefresh is { Slot.IsClosed: false } pending &&
                OpenAnalysisSlots.Contains(pending.Slot) && !analysisLifetime.IsCancellationRequested)
            {
                entropyPendingRefresh = null;
                _ = RefreshEntropySlotAsync(
                    pending.Slot, pending.Debounce, pending.PlaybackAdvance,
                    pending.ForceRefresh, pending.ExternalToken);
            }
        }
    }
}
