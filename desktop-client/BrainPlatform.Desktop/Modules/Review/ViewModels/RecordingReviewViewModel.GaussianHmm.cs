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
        GaussianHmmAnalysis.Clear("Gaussian-HMM 面板已关闭。");
        slot.ClearComputedWindowRange();
        slot.AnalysisPreparationText = string.Empty;
    }

    private void CancelGaussianHmmRequest(string? pendingMessage = null)
    {
        SolverLane(GaussianHmmPanelId).Cancel();
        MarkGaussianHmmPending(pendingMessage);
    }

    private void MarkGaussianHmmPending(string? pendingMessage)
    {
        if (GaussianHmmAnalysis.HasData)
            GaussianHmmAnalysis.MarkStale(pendingMessage ?? "分析输入已失效，等待重新拟合…");
        if (!string.IsNullOrEmpty(pendingMessage))
            GaussianHmmAnalysis.SetLoadingStatus(pendingMessage);
    }

    internal Task RefreshGaussianHmmSlotAsync(
        ReviewAnalysisCardViewModel slot,
        bool debounce = false,
        bool forceRefresh = false,
        CancellationToken externalToken = default)
    {
        if (!CanScheduleWindow(slot, GaussianHmmPanelId, false, forceRefresh)) return Task.CompletedTask;
        if (analysisAlgorithmClient is not IGaussianHmmClient client)
        {
            GaussianHmmAnalysis.Clear("当前客户端未配置 Gaussian-HMM 服务。");
            slot.AnalysisPreparationText = "当前客户端未配置 Gaussian-HMM 服务。";
            slot.ReportDispatchFailure(slot.AnalysisPreparationText);
            RaiseActiveSlotPreparationIfSame(slot);
            return Task.CompletedTask;
        }

        var previousWindow = slot.CompletedWindow;
        return ScheduleWindowAsync(slot, debounce, forceRefresh, externalToken, message => GaussianHmmAnalysis.Clear(message), ComputeAsync);

        async Task ComputeAsync(CancellationToken token)
        {
            var canReuseCurrentResult = GaussianHmmAnalysis.HasData && !GaussianHmmAnalysis.IsStale;
            MarkGaussianHmmPending("正在拟合多通道观测空间 Gaussian-HMM…");
            using var loading = slot.BeginLoading("正在拟合 Gaussian-HMM…");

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

                var response = await client.AnalyzeGaussianHmmAsync(recorded.Id, request, token).WaitAsync(token);
                if (token.IsCancellationRequested || slot.IsClosed) return;

                lastHmmRequestKey = reqKey;
                GaussianHmmAnalysis.CursorSeconds = PositionSeconds;
                GaussianHmmAnalysis.ApplyResponse(response);
                slot.IsStale = false;
                slot.SetExecutionSnapshot(ExecutionSnapshotParser.TryExtractFromProvenance(response.Provenance));
                RememberLinkResult(GaussianHmmPanelId, slot, response.ActualStartSeconds, response.ActualEndSeconds);
                slot.AnalysisPreparationText = $"K={response.StateCount} · BIC={response.Convergence.Bic:F0}";
                RaiseActiveSlotPreparationIfSame(slot);
            }
            catch (OperationCanceledException) when (token.IsCancellationRequested) { }
            catch (Exception ex)
            {
                if (!token.IsCancellationRequested && !slot.IsClosed)
                {
                    slot.ReportDispatchFailure(ex);
                    GaussianHmmAnalysis.Clear($"Gaussian-HMM 不可用：{ex.Message}");
                    slot.ClearComputedWindowRange();
                    slot.AnalysisPreparationText = "Gaussian-HMM 未收敛或不可用";
                    RaiseActiveSlotPreparationIfSame(slot);
                }
            }
        }
    }
}
