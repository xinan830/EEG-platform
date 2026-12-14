using System.ComponentModel;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal const string MicrostatesPanelId = "microstates";

    private CancellationTokenSource? microstatesCancellation;
    private long microstatesRevision;

    public MicrostatesReviewAnalysisViewModel MicrostatesAnalysis { get; } = new();
    public ICommand OpenMicrostatesAnalysisCommand { get; private set; } = null!;
    public ICommand RunMicrostatesAnalysisCommand { get; private set; } = null!;
    public bool IsMicrostatesAnalysisPanelOpen => ActiveAnalysisPanelKind == ReviewAnalysisPanelKind.Microstates;

    private void InitializeMicrostatesAnalysis()
    {
        OpenMicrostatesAnalysisCommand =
            new AsyncRelayCommand(() => OpenAnalysisAsync(MicrostatesPanelId), ReportCommandError);
        RunMicrostatesAnalysisCommand = new AsyncRelayCommand(async () =>
        {
            if (GetOpenSlot(MicrostatesPanelId) is { } slot && !slot.IsClosed)
                await RefreshMicrostatesSlotAsync(slot, debounce: false);
        }, ReportCommandError);
        MicrostatesAnalysis.PropertyChanged += OnMicrostatesAnalysisPropertyChanged;
    }

    private void OnMicrostatesAnalysisPropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (GetOpenSlot(MicrostatesPanelId) is not { } slot || slot.IsClosed) return;
        if (e.PropertyName is nameof(MicrostatesReviewAnalysisViewModel.SelectedClusterCount) or
            nameof(MicrostatesReviewAnalysisViewModel.SelectedBandpass) or
            nameof(MicrostatesReviewAnalysisViewModel.SelectedWindowSeconds) or
            nameof(MicrostatesReviewAnalysisViewModel.SelectedMinSegmentMs))
        {
            _ = RefreshMicrostatesSlotAsync(slot, debounce: true);
        }
    }

    private void ClearMicrostatesSlot(ReviewAnalysisCardViewModel slot)
    {
        CancelMicrostatesRequest();
        MicrostatesAnalysis.Clear("微状态分析面板已关闭。");
        slot.AnalysisPreparationText = string.Empty;
    }

    private void CancelMicrostatesRequest(string? pendingMessage = null)
    {
        Interlocked.Increment(ref microstatesRevision);
        microstatesCancellation?.Cancel();
        if (!string.IsNullOrEmpty(pendingMessage))
            MicrostatesAnalysis.SetLoadingStatus(pendingMessage);
    }

    internal void UpdateMicrostatesCursor(double positionSeconds)
    {
        if (GetOpenSlot(MicrostatesPanelId) is null) return;
        MicrostatesAnalysis.SetCursorSeconds(positionSeconds);
    }

    internal Task SeekFromMicrostatesAsync(double relativeMs)
    {
        var baseStart = MicrostatesAnalysis.ActualStartSeconds ?? 0.0;
        var target = Math.Clamp(baseStart + relativeMs / 1000.0, 0.0, Math.Max(0.0, DurationSeconds));
        return SeekAsync(target);
    }

    internal async Task RefreshMicrostatesSlotAsync(
        ReviewAnalysisCardViewModel slot,
        bool debounce = false,
        CancellationToken externalToken = default)
    {
        if (slot.IsClosed || slot.AlgorithmId != MicrostatesPanelId) return;

        if (analysisAlgorithmClient is not IMicrostatesClient client)
        {
            MicrostatesAnalysis.Clear("当前客户端未配置脑电微状态计算服务。");
            slot.AnalysisPreparationText = "当前客户端未配置脑电微状态计算服务。";
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (Preprocessing.AreScientificInputsBlocked)
        {
            var blocked = Preprocessing.HasUnsavedChannelIdentities ? "通道身份尚未保存，分析已暂停。" : Preprocessing.ReferenceStatusText;
            MicrostatesAnalysis.Clear(blocked);
            slot.AnalysisPreparationText = blocked;
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        CancelMicrostatesRequest("正在执行全脑平均参考与微状态聚类…");
        var revision = Volatile.Read(ref microstatesRevision);
        using var cts = CancellationTokenSource.CreateLinkedTokenSource(analysisLifetime.Token, externalToken);
        microstatesCancellation = cts;
        var token = cts.Token;

        try
        {
            if (debounce) await Task.Delay(180, token);
            token.ThrowIfCancellationRequested();

            slot.AnalysisPreparationText = "正在计算脑电微状态…";
            RaiseActiveSlotPreparationIfSame(slot);

            var recorded = analysisRecording ?? await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
            token.ThrowIfCancellationRequested();

            var selection = montageSelection.Capture();
            var montage = ResolveAnalysisMontage(recorded, selection.SelectedMontage);
            if (selection.SelectedMontage is not null && montage is null)
                throw new ReviewInputMappingException("montage_snapshot_unavailable",
                    "后端没有当前导联快照，不能沿用旧导联结果。", "montage");

            var windowSeconds = Math.Min(MicrostatesAnalysis.SelectedWindowSeconds, Math.Max(10d, DurationSeconds));
            if (DurationSeconds < 10d)
            {
                MicrostatesAnalysis.Clear("微状态分析至少需要 10 秒有效录音。");
                slot.AnalysisPreparationText = "有效录音不足 10 秒。";
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }

            var startSeconds = Math.Clamp(
                PositionSeconds - windowSeconds * 0.5d,
                0d,
                Math.Max(0d, DurationSeconds - windowSeconds));

            var request = new MicrostatesAnalyzeRequest(
                StartSeconds: startSeconds,
                WindowSeconds: windowSeconds,
                ClusterCount: MicrostatesAnalysis.SelectedClusterCount,
                Bandpass: MicrostatesAnalysis.SelectedBandpass,
                MinSegmentMs: MicrostatesAnalysis.SelectedMinSegmentMs,
                SmoothWindowMs: 20.0d,
                MontageId: montage?.Id,
                Preprocessing: Preprocessing.BuildPayload(allowArtifactRemoval: true),
                LowHz: 1.0d,
                HighHz: 50.0d,
                NotchHz: 50.0d);

            var response = await client.ComputeMicrostatesAsync(recorded.Id, request, token);
            if (token.IsCancellationRequested || slot.IsClosed || revision != Volatile.Read(ref microstatesRevision))
                return;

            MicrostatesAnalysis.ApplyResponse(response, PositionSeconds);
            slot.IsStale = false;
            slot.AnalysisPreparationText = string.Empty;
            RaiseActiveSlotPreparationIfSame(slot);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception ex)
        {
            if (token.IsCancellationRequested || slot.IsClosed || revision != Volatile.Read(ref microstatesRevision))
                return;
            MicrostatesAnalysis.Clear($"微状态计算失败：{ex.Message}");
            slot.AnalysisPreparationText = $"微状态计算失败：{ex.Message}";
            RaiseActiveSlotPreparationIfSame(slot);
        }
        finally
        {
            if (ReferenceEquals(microstatesCancellation, cts))
                microstatesCancellation = null;
        }
    }
}
