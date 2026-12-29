using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal const string SpikeNet2IedPanelId = "spikenet2_ied";

    private CancellationTokenSource? spikeNet2Cancellation;

    public SpikeNet2ReviewViewModel SpikeNet2Analysis { get; } = new();
    public ICommand OpenSpikeNet2AnalysisCommand { get; private set; } = null!;
    public bool IsSpikeNet2AnalysisPanelOpen => ActiveAnalysisPanelKind == ReviewAnalysisPanelKind.SpikeNet2Ied;

    private void InitializeSpikeNet2Analysis()
    {
        OpenSpikeNet2AnalysisCommand =
            new AsyncRelayCommand(() => OpenAnalysisAsync(SpikeNet2IedPanelId), ReportCommandError);
        SpikeNet2Analysis.SleepResult = () => SleepStagingAnalysis.Result;
        SleepStagingAnalysis.PropertyChanged += (_, e) =>
        {
            if (e.PropertyName == nameof(SleepStagingAnalysis.Epochs))
                SpikeNet2Analysis.ResetSleepSummary();
        };
        SpikeNet2Analysis.SeekToTimeRequested = seconds => _ = SeekAsync(seconds);
        SpikeNet2Analysis.RetryRegistrationAsync = () =>
            GetOpenSlot(SpikeNet2IedPanelId) is { } slot ? RefreshSpikeNet2SlotAsync(slot) : Task.CompletedTask;
        SpikeNet2Analysis.SnapshotChanged = snapshot => GetOpenSlot(SpikeNet2IedPanelId)?.SetExecutionSnapshot(snapshot);
    }

    private void ClearSpikeNet2Slot(ReviewAnalysisCardViewModel slot)
    {
        CancelSpikeNet2Request();
        SpikeNet2Analysis.Clear("AI 癫痫样放电检测面板已关闭。");
        slot.AnalysisPreparationText = string.Empty;
    }

    private void CancelSpikeNet2Request()
    {
        var old = Interlocked.Exchange(ref spikeNet2Cancellation, null);
        if (old is null) return;
        old.Cancel();
        old.Dispose();
    }

    internal void UpdateSpikeNet2Cursor(double positionSeconds)
    {
        if (GetOpenSlot(SpikeNet2IedPanelId) is null) return;
        SpikeNet2Analysis.SetCursorSeconds(positionSeconds);
    }

    internal void SyncSpikeNet2ViewerContrast()
    {
        var montageLabel = CurrentViewingMontage?.Name ?? AcquisitionMontage?.Name ?? "默认导联";
        var filterLabel = string.IsNullOrWhiteSpace(Preprocessing.DisplayFilterSummary)
            ? "当前显示滤波" : Preprocessing.DisplayFilterSummary.Trim();
        var prepEnabled = Preprocessing.HasAnyActivePreprocessing;
        SpikeNet2Analysis.UpdateViewerContrast(montageLabel, filterLabel, prepEnabled);
    }

    internal async Task RefreshSpikeNet2SlotAsync(
        ReviewAnalysisCardViewModel slot, CancellationToken externalToken = default)
    {
        if (slot.IsClosed || slot.AlgorithmId != SpikeNet2IedPanelId) return;
        SpikeNet2Analysis.SetCursorSeconds(PositionSeconds);
        SyncSpikeNet2ViewerContrast();
        if (analysisAlgorithmClient is not ISpikeNet2IedClient client)
        {
            SpikeNet2Analysis.Clear("当前后端客户端未实现 SpikeNet2 IED 接口。");
            return;
        }
        CancelSpikeNet2Request();
        var cts = CancellationTokenSource.CreateLinkedTokenSource(analysisLifetime.Token, externalToken);
        spikeNet2Cancellation = cts;
        var token = cts.Token;
        try
        {
            if (analysisRecording is null)
                SpikeNet2Analysis.Clear("正在登记当前录音…");
            var recording = await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
            if (token.IsCancellationRequested || slot.IsClosed) return;
            slot.AnalysisPreparationText = "固定输入独立于阅图设置 · 未自动扫描";
            await SpikeNet2Analysis.LoadRecordingAsync(client, recording.Id, token);
            if (!token.IsCancellationRequested && !slot.IsClosed)
                slot.SetExecutionSnapshot(SpikeNet2Analysis.CurrentRun?.ExecutionSnapshot);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception ex)
        {
            if (!token.IsCancellationRequested && !slot.IsClosed)
                SpikeNet2Analysis.Clear($"无法准备录音，请点击「刷新」重试。{ex.Message}");
        }
    }
}
