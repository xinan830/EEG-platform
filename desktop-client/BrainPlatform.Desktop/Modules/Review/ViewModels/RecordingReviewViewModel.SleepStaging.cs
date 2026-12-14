using System.ComponentModel;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal const string SleepStagingPanelId = "sleep_staging";

    private CancellationTokenSource? sleepStagingCancellation;
    private long sleepStagingRevision;

    public SleepStagingReviewAnalysisViewModel SleepStagingAnalysis { get; } = new();
    public ICommand OpenSleepStagingAnalysisCommand { get; private set; } = null!;
    public bool IsSleepStagingAnalysisPanelOpen => ActiveAnalysisPanelKind == ReviewAnalysisPanelKind.SleepStaging;
    private string? SleepStagingIdentityBlockReason => Preprocessing.HasUnsavedChannelIdentities
        ? "通道身份尚未保存，睡眠分期已暂停。" : null;

    private void InitializeSleepStagingAnalysis()
    {
        OpenSleepStagingAnalysisCommand =
            new AsyncRelayCommand(() => OpenAnalysisAsync(SleepStagingPanelId), ReportCommandError);
        SleepStagingAnalysis.PropertyChanged += OnSleepStagingAnalysisPropertyChanged;
    }

    private void OnSleepStagingAnalysisPropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (loadingAnalysisParameters) return;
        if (GetOpenSlot(SleepStagingPanelId) is not { } slot || slot.IsClosed) return;
        if (e.PropertyName is nameof(SleepStagingReviewAnalysisViewModel.SelectedEegChannel) or
            nameof(SleepStagingReviewAnalysisViewModel.SelectedEogSourceKey) or
            nameof(SleepStagingReviewAnalysisViewModel.SelectedEmgSourceKey))
        {
            _ = RefreshSleepStagingSlotAsync(slot);
        }
    }

    private void ClearSleepStagingSlot(ReviewAnalysisCardViewModel slot)
    {
        CancelSleepStagingRequest();
        SleepStagingAnalysis.Clear("睡眠分期面板已关闭。");
        slot.AnalysisPreparationText = string.Empty;
    }

    private void CancelSleepStagingRequest()
    {
        Interlocked.Increment(ref sleepStagingRevision);
        sleepStagingCancellation?.Cancel();
    }

    internal void UpdateSleepStagingCursor(double positionSeconds)
    {
        if (GetOpenSlot(SleepStagingPanelId) is null) return;
        SleepStagingAnalysis.SetCursorSeconds(positionSeconds, TimeDisplay);
    }

    internal Task SeekFromSleepStagingEpochAsync(double startSeconds) => SeekAsync(startSeconds);
    internal Task SeekFromSleepMicrostructureAsync(double seconds) => SeekAsync(seconds);

    internal async Task DetectSleepMicrostructureAsync()
    {
        var slot = GetOpenSlot(SleepStagingPanelId);
        if (slot?.Coordinator is null || analysisAlgorithmClient is not ISleepStagingClient client) return;
        if (SleepStagingAnalysis.StagingDigest is not { Length: 64 } digest)
        {
            SleepStagingAnalysis.SetMicrostructureStatus("请先完成睡眠分期。");
            return;
        }
        var revision = SleepStagingAnalysis.MicrostructureRevision;
        try
        {
            SleepStagingAnalysis.SetMicrostructureStatus("正在检测睡眠微结构…");
            var recorded = await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, analysisLifetime.Token);
            var selection = montageSelection.Capture();
            var request = new SleepStagingRequest(
                ResolveAnalysisMontage(recorded, selection.SelectedMontage)?.Id,
                SleepStagingAnalysis.ResolveRequestedEeg(),
                SleepStagingAnalysis.ResolveRequestedEog(),
                SleepStagingAnalysis.ResolveRequestedEmg());
            var response = await client.ComputeSleepMicrostructureAsync(
                recorded.Id, new SleepMicrostructureRequest(
                    request, digest, Preprocessing.BuildPayload(allowArtifactRemoval: false).ArtifactRejection),
                    analysisLifetime.Token);
            if (revision != SleepStagingAnalysis.MicrostructureRevision
                || !string.Equals(digest, SleepStagingAnalysis.StagingDigest, StringComparison.Ordinal))
                return;
            SleepStagingAnalysis.ApplyMicrostructure(response);
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            SleepStagingAnalysis.SetMicrostructureStatus($"睡眠微结构不可用：{ex.Message}");
        }
    }

    internal async Task RefreshSleepStagingSlotAsync(
        ReviewAnalysisCardViewModel slot,
        CancellationToken externalToken = default)
    {
        if (slot.IsClosed || slot.AlgorithmId != SleepStagingPanelId) return;
        CancelSleepStagingRequest();

        if (analysisAlgorithmClient is not ISleepStagingClient client)
        {
            SleepStagingAnalysis.Clear("当前客户端未配置睡眠分期服务。");
            slot.AnalysisPreparationText = "当前客户端未配置睡眠分期服务。";
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (SleepStagingIdentityBlockReason is { } blocked)
        {
            SleepStagingAnalysis.Clear(blocked);
            slot.AnalysisPreparationText = blocked;
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        SleepStagingAnalysis.Clear("正在读取原始宽带信号并执行睡眠分期…", isLoading: true);
        var revision = Volatile.Read(ref sleepStagingRevision);
        using var cts = CancellationTokenSource.CreateLinkedTokenSource(analysisLifetime.Token, externalToken);
        sleepStagingCancellation = cts;
        var token = cts.Token;

        try
        {
            var recorded = await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
            token.ThrowIfCancellationRequested();
            if (slot.IsClosed || revision != Volatile.Read(ref sleepStagingRevision)) return;

            var selection = montageSelection.Capture();
            var montage = ResolveAnalysisMontage(recorded, selection.SelectedMontage);
            if (selection.SelectedMontage is not null && montage is null)
            {
                const string msg = "后端没有当前导联快照，不能执行睡眠分期。";
                SleepStagingAnalysis.Clear(msg);
                slot.AnalysisPreparationText = msg;
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }

            var options = await client.GetSleepStagingOptionsAsync(recorded.Id, montage?.Id, token);
            token.ThrowIfCancellationRequested();
            if (slot.IsClosed || revision != Volatile.Read(ref sleepStagingRevision)) return;

            loadingAnalysisParameters = true;
            try
            {
                SleepStagingAnalysis.ApplyOptions(options);
            }
            finally
            {
                loadingAnalysisParameters = false;
            }

            if (!options.IsEligible)
            {
                var message = options.BlockingMessage ?? "当前录音不满足睡眠分期输入要求。";
                SleepStagingAnalysis.Clear(message);
                slot.AnalysisPreparationText = message;
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }

            var request = new SleepStagingRequest(
                MontageId: montage?.Id,
                EegChannel: SleepStagingAnalysis.ResolveRequestedEeg(),
                EogSourceKey: SleepStagingAnalysis.ResolveRequestedEog(),
                EmgSourceKey: SleepStagingAnalysis.ResolveRequestedEmg());

            var response = await client.ComputeSleepStagingAsync(recorded.Id, request, token);
            token.ThrowIfCancellationRequested();
            if (slot.IsClosed || revision != Volatile.Read(ref sleepStagingRevision)) return;

            SleepStagingAnalysis.ApplyResponse(response, PositionSeconds, TimeDisplay);
            slot.IsStale = false;
            slot.AnalysisPreparationText = string.Empty;
            RaiseActiveSlotPreparationIfSame(slot);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception ex)
        {
            if (slot.IsClosed || revision != Volatile.Read(ref sleepStagingRevision)) return;
            var msg = $"睡眠分期不可用：{ex.Message}";
            SleepStagingAnalysis.Clear(msg);
            slot.AnalysisPreparationText = msg;
            RaiseActiveSlotPreparationIfSame(slot);
        }
        finally
        {
            if (ReferenceEquals(sleepStagingCancellation, cts)) sleepStagingCancellation = null;
        }
    }
}
