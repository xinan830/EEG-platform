using System.ComponentModel;
using System.Text.Json;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal const string ConnectivityPanelId = "connectivity";

    private CancellationTokenSource? connectivityCancellation;
    private long connectivityRevision;
    private double? lastConnectivityCursorSeconds;
    private ReviewAnalysisCardViewModel? connectivityPendingSlot;
    private string? lastConnectivityRequestKey;

    public ConnectivityReviewAnalysisViewModel ConnectivityAnalysis { get; } = new();
    public ICommand OpenConnectivityAnalysisCommand { get; private set; } = null!;
    public bool IsConnectivityAnalysisPanelOpen => ActiveAnalysisPanelKind == ReviewAnalysisPanelKind.Connectivity;

    private void InitializeConnectivityAnalysis()
    {
        OpenConnectivityAnalysisCommand =
            new AsyncRelayCommand(() => OpenAnalysisAsync(ConnectivityPanelId), ReportCommandError);
        ConnectivityAnalysis.PropertyChanged += OnConnectivityAnalysisPropertyChanged;
    }

    private void OnConnectivityAnalysisPropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (GetOpenSlot(ConnectivityPanelId) is not { } slot || slot.IsClosed) return;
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
        lastConnectivityRequestKey = null;
        lastConnectivityCursorSeconds = null;
        if (ReferenceEquals(connectivityPendingSlot, slot)) connectivityPendingSlot = null;
        ConnectivityAnalysis.Clear("功能连接面板已关闭。");
        slot.AnalysisPreparationText = string.Empty;
    }

    private void CancelConnectivityRequest(string? pendingMessage = null)
    {
        Interlocked.Increment(ref connectivityRevision);
        connectivityCancellation?.Cancel();
        connectivityPendingSlot = null;
        if (!string.IsNullOrEmpty(pendingMessage))
            ConnectivityAnalysis.SetLoadingStatus(pendingMessage);
    }

    internal async Task RefreshConnectivitySlotAsync(
        ReviewAnalysisCardViewModel slot,
        bool debounce = false,
        bool playbackAdvance = false,
        CancellationToken externalToken = default)
    {
        if (slot.IsClosed || slot.AlgorithmId != ConnectivityPanelId || isTimelineDragging) return;
        if (playbackAdvance && lastConnectivityCursorSeconds is { } prev && Math.Abs(PositionSeconds - prev) < 1.0d)
            return;

        if (analysisAlgorithmClient is not IConnectivityClient client)
        {
            ConnectivityAnalysis.Clear("当前客户端未配置功能连接计算服务。");
            slot.AnalysisPreparationText = "当前客户端未配置功能连接计算服务。";
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (Preprocessing.AreScientificInputsBlocked)
        {
            var blocked = Preprocessing.HasUnsavedChannelIdentities ? "通道身份尚未保存，分析已暂停。" : Preprocessing.ReferenceStatusText;
            ConnectivityAnalysis.Clear(blocked);
            slot.AnalysisPreparationText = blocked;
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (connectivityCancellation is not null)
        {
            connectivityPendingSlot = slot;
            if (!playbackAdvance)
            {
                Interlocked.Increment(ref connectivityRevision);
                connectivityCancellation.Cancel();
            }
            return;
        }

        CancelConnectivityRequest("正在计算当前窗口功能连接…");
        var revision = Volatile.Read(ref connectivityRevision);
        var cts = CancellationTokenSource.CreateLinkedTokenSource(analysisLifetime.Token, externalToken);
        connectivityCancellation = cts;
        var token = cts.Token;

        try
        {
            if (debounce) await Task.Delay(140, token);
            token.ThrowIfCancellationRequested();

            slot.AnalysisPreparationText = "正在计算功能连接…";
            RaiseActiveSlotPreparationIfSame(slot);

            var recorded = analysisRecording ?? await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
            token.ThrowIfCancellationRequested();

            var selection = montageSelection.Capture();
            var montage = ResolveAnalysisMontage(recorded, selection.SelectedMontage);
            if (selection.SelectedMontage is not null && montage is null)
                throw new ReviewInputMappingException("montage_snapshot_unavailable",
                    "后端没有当前导联快照，不能沿用旧导联结果。", "montage");

            var windowSeconds = Math.Min(ConnectivityAnalysis.SelectedWindowSeconds, Math.Max(2d, DurationSeconds));
            if (ConnectivityAnalysis.SelectedBand == "delta" && (windowSeconds < 25d || DurationSeconds < 25d))
            {
                ConnectivityAnalysis.Clear("Delta 至少需要 25 秒窗口和 25 秒有效录音。");
                slot.AnalysisPreparationText = "Delta 至少需要 25 秒窗口和 25 秒有效录音。";
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }
            var startSeconds = Math.Clamp(
                PositionSeconds - windowSeconds * 0.5d,
                0d,
                Math.Max(0d, DurationSeconds - windowSeconds));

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

            var requestKey = recorded.SamplingRateHz is { } sampleRate && sampleRate > 0d
                ? $"{recorded.Id}:{Math.Floor(request.StartSeconds * sampleRate)}:{Math.Round(request.WindowSeconds * sampleRate)}:{request.Metric}:{request.Band}:{request.MontageId}:{JsonSerializer.Serialize(request.Preprocessing)}"
                : $"{recorded.Id}:{JsonSerializer.Serialize(request)}";
            if (playbackAdvance && requestKey == lastConnectivityRequestKey)
            {
                lastConnectivityCursorSeconds = PositionSeconds;
                ConnectivityAnalysis.SetLoadingStatus(string.Empty);
                slot.AnalysisPreparationText = string.Empty;
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }
            var response = await client.ComputeConnectivityWindowAsync(recorded.Id, request, token);
            if (token.IsCancellationRequested || slot.IsClosed || revision != Volatile.Read(ref connectivityRevision))
                return;

            lastConnectivityRequestKey = requestKey;
            lastConnectivityCursorSeconds = PositionSeconds;
            ConnectivityAnalysis.ApplyResponse(response, TimeDisplay);
            slot.IsStale = false;
            slot.AnalysisPreparationText = string.Empty;
            RaiseActiveSlotPreparationIfSame(slot);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception ex) when (!token.IsCancellationRequested)
        {
            if (slot.IsClosed || revision != Volatile.Read(ref connectivityRevision)) return;
            ConnectivityAnalysis.Clear($"功能连接不可用：{ex.Message}");
            slot.AnalysisPreparationText = $"功能连接不可用：{ex.Message}";
            RaiseActiveSlotPreparationIfSame(slot);
        }
        finally
        {
            if (ReferenceEquals(connectivityCancellation, cts))
            {
                connectivityCancellation = null;
                var pendingSlot = connectivityPendingSlot;
                connectivityPendingSlot = null;
                if (pendingSlot is not null && !pendingSlot.IsClosed && OpenAnalysisSlots.Contains(pendingSlot))
                {
                    _ = RefreshConnectivitySlotAsync(pendingSlot);
                }
            }
            cts.Dispose();
        }
    }
}
