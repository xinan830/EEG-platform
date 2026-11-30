using System.Net;
using BrainPlatform.Desktop.Modules.Acquisition.Contracts;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Montages.Domain;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public async Task Full_run_panel_loads_complete_history_or_reports_failure_without_single_window_fallback(bool fail)
    {
        var configuration = Configuration();
        var catalog = new RecordingMontageCatalogResult(null, AcquisitionMontageStatus.MissingSnapshot,
            new RawSignalViewDefinition(["F3", "F7"]), [], []);
        var provider = new FullRunPanelProvider { Fail = fail };
        await using var vm = new RecordingReviewViewModel(new FakeReader(Manifest(configuration), 100), catalog,
            recordingDirectory: "_temp/full-run-review-fixture", analysisCoordinators: [new ReviewAnalysisCoordinator(provider)]);
        await vm.InitializeAsync();
        await vm.SeekAsync(6);
        if (fail)
            await Assert.ThrowsAsync<AlgorithmApiException>(() => vm.OpenAnalysisAsync("stft"));
        else
            await vm.OpenAnalysisAsync("stft");

        Assert.Equal(1, provider.Ensures);
        Assert.Equal(1, provider.FullLoads);
        Assert.Equal(0, provider.WindowLoads);
        Assert.Equal(!fail, vm.StftAnalysis.IsFullRunLoaded);
        if (fail)
        {
            Assert.Contains("结果校验失败", vm.AnalysisPreparationText);
            Assert.Null(vm.StftAnalysis.Preview);
        }
        else
        {
            Assert.Equal(4, vm.StftAnalysis.Preview!.TimesSeconds.Length);
            await vm.SeekAsync(7);
            Assert.Equal(0, provider.WindowLoads);
            Assert.Contains("2–7 s", vm.StftAnalysis.CurrentWindowRangeText);
        }
    }

    [Fact]
    public async Task Closing_full_run_panel_discards_late_result_and_leaves_it_detached()
    {
        var configuration = Configuration();
        var catalog = new RecordingMontageCatalogResult(null, AcquisitionMontageStatus.MissingSnapshot,
            new RawSignalViewDefinition(["F3", "F7"]), [], []);
        var provider = new FullRunPanelProvider { Defer = true };
        await using var vm = new RecordingReviewViewModel(new FakeReader(Manifest(configuration), 100), catalog,
            recordingDirectory: "_temp/full-run-review-fixture", analysisCoordinators: [new ReviewAnalysisCoordinator(provider)]);
        await vm.InitializeAsync();
        var opening = vm.OpenAnalysisAsync("stft");
        await provider.Started.Task.WaitAsync(TimeSpan.FromSeconds(3));
        var closing = vm.CloseAnalysisAsync("stft");
        Assert.True(provider.PendingToken.IsCancellationRequested);
        provider.Release.SetResult();
        await Task.WhenAll(opening, closing).WaitAsync(TimeSpan.FromSeconds(3));
        Assert.False(vm.IsStftSlotOpen);
        Assert.False(vm.IsAnalysisAttached);
        Assert.Null(vm.StftAnalysis.Preview);
        Assert.Equal(0, provider.WindowLoads);
    }

    private sealed class FullRunPanelProvider : IReviewAlgorithmAdapter
    {
        private readonly PanelProvider inner = new("stft");
        public string AlgorithmId => "stft";
        public bool SupportsFullRunReview => true;
        public bool SupportsOnDemandWindows => true;
        public bool Fail { get; init; }
        public bool Defer { get; init; }
        public int Ensures { get; private set; }
        public int FullLoads { get; private set; }
        public int WindowLoads { get; private set; }
        public CancellationToken PendingToken { get; private set; }
        public TaskCompletionSource Started { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public TaskCompletionSource Release { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public Task<RegisteredRecording> RegisterAsync(string directory, CancellationToken token, IReadOnlyList<MontageProfile>? profiles = null) =>
            inner.RegisterAsync(directory, token, profiles);
        public Task<AlgorithmCatalogItem> GetAlgorithmAsync(CancellationToken token) => inner.GetAlgorithmAsync(token);
        public Task<AnalysisRunResponse> EnsureRunAsync(AnalysisRunRequest request, Action<AnalysisRunResponse>? progress, CancellationToken token)
        {
            Ensures++;
            return Task.FromResult(new AnalysisRunResponse("run-stft-1", "registered", "official_algorithm", "completed", "v1",
                new TimeRange(0, 100), new TimeRange(0, 100), null, null, null, DateTimeOffset.UtcNow, DateTimeOffset.UtcNow));
        }
        public async Task<StructuredPreviewResponse> LoadStructuredPreviewAsync(string runId, int maxCells, CancellationToken token)
        {
            FullLoads++;
            PendingToken = token;
            Started.TrySetResult();
            if (Defer) await Release.Task;
            if (Fail) throw new AlgorithmApiException(HttpStatusCode.Conflict, "ARTIFACT_INTEGRITY_FAILED", "结果校验失败");
            return ReviewFullRunAnalysisTests.BuildStftStructuredPreview();
        }
        public Task<WindowPreviewResponse> LoadAsync(string recordingId, string runId, long cursorSample, CancellationToken token)
        {
            WindowLoads++;
            throw new InvalidOperationException("Full history must not fall back to one window.");
        }
    }
}
