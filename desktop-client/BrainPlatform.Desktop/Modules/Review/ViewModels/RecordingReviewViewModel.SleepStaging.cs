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
        sleepDetection?.Cancel();
    }

    internal void UpdateSleepStagingCursor(double positionSeconds)
    {
        if (GetOpenSlot(SleepStagingPanelId) is null) return;
        SleepStagingAnalysis.SetCursorSeconds(positionSeconds, TimeDisplay);
    }

    internal Task SeekFromSleepStagingEpochAsync(double startSeconds) => SeekAsync(startSeconds);
    internal Task SeekFromSleepMicrostructureAsync(double seconds) => SeekAsync(seconds);

    private bool applyingReview;

    internal async Task ApplySleepReviewAsync(string action, SleepReviewDto? saved = null)
    {
        var source = SleepStagingAnalysis.Result;
        if (applyingReview || source?.StagingDigest is not { Length: 64 } digest ||
            analysisAlgorithmClient is not ISleepStagingClient client) return;
        var review = saved ?? source.Review ?? new SleepReviewDto(digest, 0, source.Epochs.Count, new());
        var changes = new Dictionary<int, string>(review.Corrections);
        if (action != "reset" && saved is null)
        {
            if (SleepStagingAnalysis.CurrentEpoch is not { } epoch) return;
            var index = epoch.EpochIndex;
            if (action == "start") review = review with { FirstEpoch = index };
            else if (action == "end") review = review with { EndExclusive = index + 1 };
            else if (action == "undo" || action == (epoch.OriginalStage ?? epoch.Stage)) changes.Remove(index);
            else changes[index] = action;
            if (review.FirstEpoch >= review.EndExclusive)
            {
                SleepStagingAnalysis.StatusText = "关灯窗不能晚于开灯窗。";
                return;
            }
        }
        applyingReview = true;
        try
        {
            var p = source.Provenance;
            var request = new SleepStagingRequest(p.MontageId, p.EegChannel, p.EogSourceKey ?? "none",
                p.EmgSourceKey ?? "none", action == "reset" ? null : review with { Corrections = changes });
            var response = await client.ComputeSleepStagingAsync(source.RecordingId, request, analysisLifetime.Token);
            if (!ReferenceEquals(source, SleepStagingAnalysis.Result)) return;
            sleepDetection?.Cancel();
            SleepStagingAnalysis.ApplyResponse(response, PositionSeconds, TimeDisplay);
            GetOpenSlot(SleepStagingPanelId)?.SetExecutionSnapshot(response.ExecutionSnapshot);
        }
        catch (Exception ex)
        {
            if (ReferenceEquals(source, SleepStagingAnalysis.Result))
                SleepStagingAnalysis.StatusText = $"复核未应用 · {ex.Message}";
        }
        finally { applyingReview = false; }
    }

    internal void CancelSleepDetection() => sleepDetection?.Cancel();

    private CancellationTokenSource? sleepDetection;

    internal async Task DetectSleepMicrostructureAsync()
    {
        var slot = GetOpenSlot(SleepStagingPanelId);
        if (slot?.Coordinator is null || analysisAlgorithmClient is not ISleepStagingClient client) return;
        if (SleepStagingAnalysis.StagingDigest is not { Length: 64 } digest)
        {
            SleepStagingAnalysis.SetMicrostructureStatus("请先完成睡眠分期。");
            return;
        }
        if (sleepDetection is not null) return;
        using var pending = CancellationTokenSource.CreateLinkedTokenSource(analysisLifetime.Token);
        sleepDetection = pending;
        SleepStagingAnalysis.ClearMicrostructure();
        var revision = SleepStagingAnalysis.MicrostructureRevision;
        try
        {
            SleepStagingAnalysis.SetMicrostructureStatus("正在检测睡眠微结构…");
            var recorded = await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, pending.Token);
            var montage = ResolveRequiredAnalysisMontage(recorded);
            var request = new SleepStagingRequest(
                montage?.Id,
                SleepStagingAnalysis.ResolveRequestedEeg(),
                SleepStagingAnalysis.ResolveRequestedEog(),
                SleepStagingAnalysis.ResolveRequestedEmg(), SleepStagingAnalysis.Result?.Review);
            var response = await client.ComputeSleepMicrostructureAsync(
                recorded.Id, new SleepMicrostructureRequest(
                    request, digest, Preprocessing.BuildPayload(allowArtifactRemoval: false).ArtifactRejection),
                    pending.Token);
            if (pending.IsCancellationRequested || revision != SleepStagingAnalysis.MicrostructureRevision
                || !string.Equals(digest, SleepStagingAnalysis.StagingDigest, StringComparison.Ordinal))
                return;
            if (response.StagingDigest != digest)
                throw new InvalidOperationException("微结构对应的分期已过期。");
            SleepStagingAnalysis.ApplyMicrostructure(response);
        }
        catch (OperationCanceledException) when (pending.IsCancellationRequested) { }
        catch (Exception ex)
        {
            if (revision == SleepStagingAnalysis.MicrostructureRevision)
                SleepStagingAnalysis.SetMicrostructureStatus($"睡眠微结构不可用：{ex.Message}");
        }
        finally { sleepDetection = null; }
    }

    internal async Task RefreshSleepStagingSlotAsync(
        ReviewAnalysisCardViewModel slot,
        CancellationToken externalToken = default)
    {
        if (slot.IsClosed || slot.AlgorithmId != SleepStagingPanelId) return;
        CancelSleepStagingRequest();

        slot.ClearDispatchFailure();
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
        using var loading = slot.BeginLoading("正在计算睡眠分期…");

        try
        {
            var recorded = await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
            token.ThrowIfCancellationRequested();
            if (slot.IsClosed || revision != Volatile.Read(ref sleepStagingRevision)) return;

            var montage = ResolveRequiredAnalysisMontage(recorded);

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
            GetOpenSlot(SleepStagingPanelId)?.SetExecutionSnapshot(response.ExecutionSnapshot);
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
            slot.ReportDispatchFailure(msg);
            slot.AnalysisPreparationText = msg;
            RaiseActiveSlotPreparationIfSame(slot);
        }
        finally
        {
            if (ReferenceEquals(sleepStagingCancellation, cts)) sleepStagingCancellation = null;
        }
    }
}
