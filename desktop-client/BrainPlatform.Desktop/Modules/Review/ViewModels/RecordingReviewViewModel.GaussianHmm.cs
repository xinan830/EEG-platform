using System.ComponentModel;
using System.Text.Json;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal const string GaussianHmmPanelId = "gaussian_hmm";

    private sealed record PendingGaussianHmmRefresh(
        ReviewAnalysisCardViewModel Slot,
        bool Debounce,
        bool ForceRefresh,
        CancellationToken ExternalToken);

    private CancellationTokenSource? hmmCancellation;
    private long hmmRevision;
    private PendingGaussianHmmRefresh? hmmPendingRefresh;
    private string? lastHmmRequestKey;

    public GaussianHmmReviewViewModel GaussianHmmAnalysis { get; } = new();
    public ICommand OpenGaussianHmmAnalysisCommand { get; private set; } = null!;
    public ICommand RunGaussianHmmAnalysisCommand { get; private set; } = null!;
    public bool IsGaussianHmmAnalysisPanelOpen => ActiveAnalysisPanelKind == ReviewAnalysisPanelKind.GaussianHmm;

    private void InitializeGaussianHmmAnalysis()
    {
        OpenGaussianHmmAnalysisCommand =
            new AsyncRelayCommand(() => OpenAnalysisAsync(GaussianHmmPanelId), ReportCommandError);
        RunGaussianHmmAnalysisCommand = new AsyncRelayCommand(async () =>
        {
            if (GetOpenSlot(GaussianHmmPanelId) is { } slot && !slot.IsClosed)
                await RefreshGaussianHmmSlotAsync(slot, debounce: false, forceRefresh: true);
        }, ReportCommandError);
        GaussianHmmAnalysis.PropertyChanged += OnGaussianHmmPropertyChanged;
    }

    private void OnGaussianHmmPropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (LinkCoordinator.IsProgrammaticSyncActive || GetOpenSlot(GaussianHmmPanelId) is not { } slot || slot.IsClosed) return;
        if (e.PropertyName == nameof(GaussianHmmReviewViewModel.SelectedBand))
            ReleaseEditedLink(slot);
        if (e.PropertyName is nameof(GaussianHmmReviewViewModel.SelectedBand) or
            nameof(GaussianHmmReviewViewModel.SelectedIntervalSeconds) or
            nameof(GaussianHmmReviewViewModel.SelectedBinMs) or
            nameof(GaussianHmmReviewViewModel.SelectedStandardizeMode) or
            nameof(GaussianHmmReviewViewModel.SelectedCovarianceType) or
            nameof(GaussianHmmReviewViewModel.SelectedStateCount) or
            nameof(GaussianHmmReviewViewModel.RandomSeed))
        {
            GaussianHmmAnalysis.MarkStale("参数已变更，等待重新拟合…");
            _ = RefreshGaussianHmmSlotAsync(slot, debounce: true);
        }
    }

    private void ClearGaussianHmmSlot(ReviewAnalysisCardViewModel slot)
    {
        CancelGaussianHmmRequest();
        lastHmmRequestKey = null;
        if (ReferenceEquals(hmmPendingRefresh?.Slot, slot)) hmmPendingRefresh = null;
        GaussianHmmAnalysis.Clear("Gaussian-HMM 面板已关闭。");
        slot.ClearComputedWindowRange();
        slot.AnalysisPreparationText = string.Empty;
    }

    private void CancelGaussianHmmRequest(string? pendingMessage = null)
    {
        Interlocked.Increment(ref hmmRevision);
        if (GaussianHmmAnalysis.HasData)
            GaussianHmmAnalysis.MarkStale(pendingMessage ?? "分析输入已失效，等待重新拟合…");
        hmmCancellation?.Cancel();
        hmmPendingRefresh = null;
        if (!string.IsNullOrEmpty(pendingMessage))
            GaussianHmmAnalysis.SetLoadingStatus(pendingMessage);
    }

    internal async Task RefreshGaussianHmmSlotAsync(
        ReviewAnalysisCardViewModel slot,
        bool debounce = false,
        bool forceRefresh = false,
        CancellationToken externalToken = default)
    {
        if (slot.IsClosed || slot.AlgorithmId != GaussianHmmPanelId || isTimelineDragging) return;

        var previousWindow = slot.CompletedWindow;
        slot.ClearComputedWindowRange();
        if (analysisAlgorithmClient is not IGaussianHmmClient client)
        {
            GaussianHmmAnalysis.Clear("当前客户端未配置 Gaussian-HMM 服务。");
            slot.AnalysisPreparationText = "当前客户端未配置 Gaussian-HMM 服务。";
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (Preprocessing.AreScientificInputsBlocked)
        {
            CancelGaussianHmmRequest();
            var blocked = Preprocessing.HasUnsavedChannelIdentities ? "通道身份尚未保存，分析已暂停。" : Preprocessing.ReferenceStatusText;
            GaussianHmmAnalysis.Clear(blocked);
            slot.AnalysisPreparationText = blocked;
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (hmmCancellation is not null)
        {
            var mergedForce = forceRefresh || (hmmPendingRefresh?.ForceRefresh ?? false);
            var mergedDebounce = debounce && !(forceRefresh || (hmmPendingRefresh is { Debounce: false }));
            hmmPendingRefresh = new(slot, mergedDebounce, mergedForce, externalToken);
            Interlocked.Increment(ref hmmRevision);
            if (GaussianHmmAnalysis.HasData)
                GaussianHmmAnalysis.MarkStale("参数或输入已变更，正在重新拟合…");
            hmmCancellation.Cancel();
            return;
        }

        var canReuseCurrentResult = GaussianHmmAnalysis.HasData && !GaussianHmmAnalysis.IsStale;
        CancelGaussianHmmRequest("正在拟合多通道观测空间 Gaussian-HMM…");
        var revision = Volatile.Read(ref hmmRevision);
        var cts = CancellationTokenSource.CreateLinkedTokenSource(analysisLifetime.Token, externalToken);
        hmmCancellation = cts;
        var token = cts.Token;

        try
        {
            if (debounce) await Task.Delay(180, token);
            token.ThrowIfCancellationRequested();

            slot.AnalysisPreparationText = "正在拟合 Gaussian-HMM…";
            RaiseActiveSlotPreparationIfSame(slot);

            var recorded = analysisRecording ?? await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
            token.ThrowIfCancellationRequested();

            var montage = ResolveRequiredAnalysisMontage(recorded);

            var (startSeconds, endSeconds) = BeginStateInterval(slot);

            var request = new GaussianHmmAnalyzeRequest(
                StartSeconds: startSeconds,
                EndSeconds: endSeconds,
                Band: GaussianHmmAnalysis.SelectedBand,
                EnvelopeBinMs: GaussianHmmAnalysis.SelectedBinMs,
                StandardizeMode: GaussianHmmAnalysis.SelectedStandardizeMode,
                StateCount: GaussianHmmAnalysis.SelectedStateCount,
                CovarianceType: GaussianHmmAnalysis.SelectedCovarianceType,
                RandomSeed: GaussianHmmAnalysis.RandomSeed,
                MontageId: montage?.Id,
                Preprocessing: Preprocessing.BuildPayload(allowArtifactRemoval: true),
                LowHz: 1.0d,
                HighHz: 50.0d,
                NotchHz: 50.0d);

            var reqKey = $"{recorded.Id}|{JsonSerializer.Serialize(request)}";
            if (!forceRefresh && previousWindow is not null && canReuseCurrentResult && string.Equals(reqKey, lastHmmRequestKey, StringComparison.Ordinal))
            {
                GaussianHmmAnalysis.MarkCurrent();
                slot.SetComputedWindowRange(previousWindow.StartSeconds, previousWindow.EndSeconds, PositionSeconds);
                slot.AnalysisPreparationText = "Gaussian-HMM 就绪";
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }

            if (GaussianHmmAnalysis.HasData)
                GaussianHmmAnalysis.MarkStale("正在拟合多通道观测空间 Gaussian-HMM…");

            var response = await client.AnalyzeGaussianHmmAsync(recorded.Id, request, token);
            if (token.IsCancellationRequested || revision != Volatile.Read(ref hmmRevision) || slot.IsClosed) return;

            lastHmmRequestKey = reqKey;
            GaussianHmmAnalysis.CursorSeconds = PositionSeconds;
            GaussianHmmAnalysis.ApplyResponse(response);
            slot.IsStale = false;
            RememberLinkResult(GaussianHmmPanelId, slot, response.ActualStartSeconds, response.ActualEndSeconds);
            slot.AnalysisPreparationText = $"K={response.StateCount} · BIC={response.Convergence.Bic:F0}";
            RaiseActiveSlotPreparationIfSame(slot);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception ex)
        {
            if (revision == Volatile.Read(ref hmmRevision) && !slot.IsClosed)
            {
                GaussianHmmAnalysis.Clear($"Gaussian-HMM 不可用：{ex.Message}");
                slot.ClearComputedWindowRange();
                slot.AnalysisPreparationText = "Gaussian-HMM 未收敛或不可用";
                RaiseActiveSlotPreparationIfSame(slot);
            }
        }
        finally
        {
            if (ReferenceEquals(hmmCancellation, cts)) hmmCancellation = null;
            cts.Dispose();
            if (hmmPendingRefresh is { Slot.IsClosed: false } pending && !analysisLifetime.IsCancellationRequested)
            {
                hmmPendingRefresh = null;
                _ = RefreshGaussianHmmSlotAsync(
                    pending.Slot, pending.Debounce, pending.ForceRefresh, pending.ExternalToken);
            }
        }
    }
}
