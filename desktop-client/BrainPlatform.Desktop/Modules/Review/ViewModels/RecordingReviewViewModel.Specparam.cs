using System.ComponentModel;
using System.Text.Json;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal const string SpecparamPanelId = "specparam";

    private CancellationTokenSource? specparamCancellation;
    private long specparamRevision;
    private double? lastSpecparamCursorSeconds;
    private SpecparamPendingRefresh? specparamPendingRefresh;
    private string? lastSpecparamRequestKey;

    private sealed record SpecparamPendingRefresh(
        ReviewAnalysisCardViewModel Slot, bool Debounce, bool PlaybackAdvance,
        bool ForceRefresh, CancellationToken ExternalToken);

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
        lastSpecparamRequestKey = null;
        lastSpecparamCursorSeconds = null;
        if (specparamPendingRefresh?.Slot == slot) specparamPendingRefresh = null;
        SpecparamAnalysis.Clear("FOOOF 谱分解面板已关闭。");
        slot.ClearComputedWindowRange();
        slot.AnalysisPreparationText = string.Empty;
    }

    private void CancelSpecparamRequest(string? pendingMessage = null)
    {
        Interlocked.Increment(ref specparamRevision);
        specparamCancellation?.Cancel();
        specparamPendingRefresh = null;
        if (!string.IsNullOrEmpty(pendingMessage))
            SpecparamAnalysis.MarkStale(pendingMessage);
    }

    internal async Task RefreshSpecparamSlotAsync(
        ReviewAnalysisCardViewModel slot,
        bool debounce = false,
        bool playbackAdvance = false,
        bool forceRefresh = false,
        CancellationToken externalToken = default)
    {
        if (slot.IsClosed || slot.AlgorithmId != SpecparamPanelId || isTimelineDragging) return;
        if (playbackAdvance && !forceRefresh && lastSpecparamCursorSeconds is { } prev && Math.Abs(PositionSeconds - prev) < 1.0d)
            return;

        if (analysisAlgorithmClient is not ISpecparamClient client)
        {
            SpecparamAnalysis.Clear("当前客户端未配置 FOOOF 谱分解计算服务。");
            slot.AnalysisPreparationText = "当前客户端未配置 FOOOF 谱分解计算服务。";
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (Preprocessing.AreScientificInputsBlocked)
        {
            var blocked = Preprocessing.HasUnsavedChannelIdentities ? "通道身份尚未保存，分析已暂停。" : Preprocessing.ReferenceStatusText;
            SpecparamAnalysis.Clear(blocked);
            slot.AnalysisPreparationText = blocked;
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (specparamCancellation is not null)
        {
            var previous = specparamPendingRefresh;
            specparamPendingRefresh = new SpecparamPendingRefresh(
                slot,
                previous is null ? debounce : previous.Debounce && debounce,
                playbackAdvance && (previous?.PlaybackAdvance ?? true),
                forceRefresh || (previous?.ForceRefresh ?? false),
                externalToken);
            if (!playbackAdvance)
            {
                Interlocked.Increment(ref specparamRevision);
                specparamCancellation.Cancel();
            }
            return;
        }

        CancelSpecparamRequest("正在执行 Welch 谱估计与 1/f 周期分解…");
        var revision = Volatile.Read(ref specparamRevision);
        var cts = CancellationTokenSource.CreateLinkedTokenSource(analysisLifetime.Token, externalToken);
        specparamCancellation = cts;
        var token = cts.Token;

        try
        {
            if (debounce) await Task.Delay(160, token);
            token.ThrowIfCancellationRequested();

            slot.AnalysisPreparationText = "正在执行 FOOOF 谱分解…";
            RaiseActiveSlotPreparationIfSame(slot);

            var recorded = analysisRecording ?? await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
            token.ThrowIfCancellationRequested();

            var montage = ResolveRequiredAnalysisMontage(recorded);

            if (DurationSeconds < 4d && !HasLockedWindow(SpecparamPanelId))
            {
                SpecparamAnalysis.Clear("FOOOF 谱分解至少需要 4 秒有效录音。");
                slot.AnalysisPreparationText = "有效录音不足 4 秒。";
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }

            var (startSeconds, _, windowSeconds) = ResolveCenteredOrLockedWindow(
                SpecparamPanelId, SpecparamAnalysis.SelectedWindowSeconds, 4d);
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

            var requestKey = recorded.SamplingRateHz is { } sampleRate && sampleRate > 0d
                ? $"{recorded.Id}:{Math.Floor(request.StartSeconds * sampleRate)}:{Math.Round(request.WindowSeconds * sampleRate)}:{request.FreqMinHz}:{request.FreqMaxHz}:{request.AperiodicMode}:{request.MaxPeaks}:{request.MontageId}:{JsonSerializer.Serialize(request.Preprocessing)}"
                : $"{recorded.Id}:{JsonSerializer.Serialize(request)}";
            if (playbackAdvance && !forceRefresh && requestKey == lastSpecparamRequestKey)
            {
                lastSpecparamCursorSeconds = PositionSeconds;
                SpecparamAnalysis.SetLoadingStatus(string.Empty);
                slot.AnalysisPreparationText = string.Empty;
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }

            var response = await client.ComputeSpecparamAsync(recorded.Id, request, token);
            if (token.IsCancellationRequested || slot.IsClosed || revision != Volatile.Read(ref specparamRevision))
                return;

            lastSpecparamRequestKey = requestKey;
            lastSpecparamCursorSeconds = PositionSeconds;
            SpecparamAnalysis.ApplyResponse(response);
            slot.IsStale = false;
            RememberLinkResult(SpecparamPanelId, slot, response.ActualStartSeconds, response.ActualEndSeconds);
            slot.AnalysisPreparationText = string.Empty;
            RaiseActiveSlotPreparationIfSame(slot);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception ex) when (!token.IsCancellationRequested)
        {
            if (slot.IsClosed || revision != Volatile.Read(ref specparamRevision)) return;
            SpecparamAnalysis.Clear($"FOOOF 谱分解失败：{ex.Message}");
            slot.AnalysisPreparationText = $"FOOOF 谱分解失败：{ex.Message}";
            RaiseActiveSlotPreparationIfSame(slot);
        }
        finally
        {
            if (ReferenceEquals(specparamCancellation, cts))
            {
                specparamCancellation = null;
                var pending = specparamPendingRefresh;
                specparamPendingRefresh = null;
                if (pending is { Slot.IsClosed: false } && OpenAnalysisSlots.Contains(pending.Slot))
                {
                    _ = RefreshSpecparamSlotAsync(
                        pending.Slot, pending.Debounce, pending.PlaybackAdvance,
                        pending.ForceRefresh, pending.ExternalToken);
                }
            }
            cts.Dispose();
        }
    }
}
