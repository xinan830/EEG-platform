using System.ComponentModel;
using System.Text.Json;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal const string PacPanelId = "pac";

    private CancellationTokenSource? pacCancellation;
    private long pacRevision;
    private double? lastPacCursorSeconds;
    private sealed record PendingPacRefresh(ReviewAnalysisCardViewModel Slot, bool Debounce,
        bool PlaybackAdvance, bool ForceRefresh, CancellationToken ExternalToken);
    private PendingPacRefresh? pacPendingRefresh;
    private string? lastPacRequestKey;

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
        if (PacAnalysis.IsUpdatingChannels || GetOpenSlot(PacPanelId) is not { } slot || slot.IsClosed) return;
        if (e.PropertyName == nameof(PacReviewAnalysisViewModel.SelectedChannel) &&
            PacAnalysis.ActiveChannelResult is { } active &&
            string.Equals(active.Channel, PacAnalysis.SelectedChannel, StringComparison.OrdinalIgnoreCase))
            return;
        if (e.PropertyName is nameof(PacReviewAnalysisViewModel.SelectedWindowSeconds) or
            nameof(PacReviewAnalysisViewModel.SelectedSurrogateCount) or
            nameof(PacReviewAnalysisViewModel.SelectedChannel))
            _ = RefreshPacSlotAsync(slot, debounce: true);
        else if (e.PropertyName == nameof(PacReviewAnalysisViewModel.FollowCursor) && PacAnalysis.FollowCursor)
            _ = RefreshPacSlotAsync(slot, debounce: false);
    }

    private void ClearPacSlot(ReviewAnalysisCardViewModel slot)
    {
        CancelPacRequest();
        lastPacRequestKey = null;
        lastPacCursorSeconds = null;
        if (ReferenceEquals(pacPendingRefresh?.Slot, slot)) pacPendingRefresh = null;
        PacAnalysis.Clear("PAC 相位—幅值耦合面板已关闭。");
        slot.AnalysisPreparationText = string.Empty;
    }

    private void CancelPacRequest(string? pendingMessage = null)
    {
        Interlocked.Increment(ref pacRevision);
        pacCancellation?.Cancel();
        pacPendingRefresh = null;
        if (!string.IsNullOrEmpty(pendingMessage))
            PacAnalysis.SetLoadingStatus(pendingMessage);
    }

    internal async Task RefreshPacSlotAsync(
        ReviewAnalysisCardViewModel slot,
        bool debounce = false,
        bool playbackAdvance = false,
        bool forceRefresh = false,
        CancellationToken externalToken = default)
    {
        if (slot.IsClosed || slot.AlgorithmId != PacPanelId || isTimelineDragging) return;
        if (playbackAdvance && !forceRefresh && lastPacCursorSeconds is { } prev && Math.Abs(PositionSeconds - prev) < 1.0d)
            return;

        if (analysisAlgorithmClient is not IPacClient client)
        {
            PacAnalysis.Clear("当前客户端未配置 PAC 计算服务。");
            slot.AnalysisPreparationText = "当前客户端未配置 PAC 服务。";
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (Preprocessing.AreScientificInputsBlocked)
        {
            CancelPacRequest();
            var blocked = Preprocessing.HasUnsavedChannelIdentities ? "通道身份尚未保存，分析已暂停。" : Preprocessing.ReferenceStatusText;
            PacAnalysis.Clear(blocked);
            slot.AnalysisPreparationText = blocked;
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (pacCancellation is not null)
        {
            if (playbackAdvance && pacPendingRefresh is { PlaybackAdvance: false }) return;
            pacPendingRefresh = new(slot, debounce, playbackAdvance, forceRefresh, externalToken);
            if (!playbackAdvance)
            {
                Interlocked.Increment(ref pacRevision);
                pacCancellation.Cancel();
            }
            return;
        }

        CancelPacRequest("正在计算 Tort MI 与循环移位 Surrogate…");
        var revision = Volatile.Read(ref pacRevision);
        var cts = CancellationTokenSource.CreateLinkedTokenSource(analysisLifetime.Token, externalToken);
        pacCancellation = cts;
        var token = cts.Token;

        try
        {
            if (debounce) await Task.Delay(160, token);
            token.ThrowIfCancellationRequested();

            slot.AnalysisPreparationText = "正在计算 PAC 相位—幅值耦合…";
            RaiseActiveSlotPreparationIfSame(slot);

            var recorded = analysisRecording ?? await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
            token.ThrowIfCancellationRequested();

            var selection = montageSelection.Capture();
            var montage = ResolveAnalysisMontage(recorded, selection.SelectedMontage);
            if (selection.SelectedMontage is not null && montage is null)
                throw new ReviewInputMappingException("montage_snapshot_unavailable",
                    "后端没有当前导联快照，不能沿用旧导联结果。", "montage");

            if (DurationSeconds < 10d)
            {
                PacAnalysis.Clear("PAC 至少需要 10 秒录音。");
                slot.AnalysisPreparationText = "有效录音不足 10 秒。";
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }

            PacAnalysis.PrepareForMontage(montage?.Id);
            var windowSeconds = Math.Min(PacAnalysis.SelectedWindowSeconds, Math.Max(10d, DurationSeconds));
            var startSeconds = Math.Clamp(PositionSeconds - windowSeconds * 0.5d, 0d, Math.Max(0d, DurationSeconds - windowSeconds));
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

            var reqKey = $"{recorded.Id}|{JsonSerializer.Serialize(request)}";
            if (!forceRefresh && string.Equals(reqKey, lastPacRequestKey, StringComparison.Ordinal) && PacAnalysis.HasData)
            {
                slot.AnalysisPreparationText = "PAC Comodulogram 就绪";
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }

            var response = await client.ComputePacAsync(recorded.Id, request, token);
            if (token.IsCancellationRequested || revision != Volatile.Read(ref pacRevision) || slot.IsClosed) return;

            lastPacRequestKey = reqKey;
            lastPacCursorSeconds = PositionSeconds;
            PacAnalysis.ApplyResponse(response);
            slot.AnalysisPreparationText = $"PAC 就绪 ({response.StartSeconds:F1}–{response.EndSeconds:F1}s)";
            RaiseActiveSlotPreparationIfSame(slot);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception ex)
        {
            if (revision == Volatile.Read(ref pacRevision) && !slot.IsClosed)
            {
                PacAnalysis.Clear($"PAC 计算失败：{ex.Message}");
                slot.AnalysisPreparationText = "PAC 计算不可用";
                RaiseActiveSlotPreparationIfSame(slot);
            }
        }
        finally
        {
            if (ReferenceEquals(pacCancellation, cts)) pacCancellation = null;
            cts.Dispose();
            if (pacPendingRefresh is { Slot.IsClosed: false } pending && !analysisLifetime.IsCancellationRequested)
            {
                pacPendingRefresh = null;
                _ = RefreshPacSlotAsync(pending.Slot, pending.Debounce, pending.PlaybackAdvance,
                    pending.ForceRefresh, pending.ExternalToken);
            }
        }
    }
}
