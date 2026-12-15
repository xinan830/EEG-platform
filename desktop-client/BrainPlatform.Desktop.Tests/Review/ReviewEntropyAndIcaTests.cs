using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Preprocessing;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using BrainPlatform.Desktop.Modules.Review.Views;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    private sealed class FakeEntropyAlgorithmClient : IAlgorithmClient, IEntropyClient
    {
        public int Calls { get; private set; }
        public TaskCompletionSource FirstRequestStarted { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public TaskCompletionSource ReleaseFirstRequest { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public TaskCompletionSource SecondRequestStarted { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public List<EntropyAnalyzeRequest> Requests { get; } = [];
        public bool HoldFirstRequest { get; set; }

        public Task<IReadOnlyList<AlgorithmCatalogItem>> ListAlgorithmsAsync(CancellationToken ct) =>
            Task.FromResult<IReadOnlyList<AlgorithmCatalogItem>>(Array.Empty<AlgorithmCatalogItem>());
        public Task<AnalysisRunResponse> CreateRunAsync(AnalysisRunRequest req, CancellationToken ct) =>
            throw new NotSupportedException();
        public Task<AnalysisRunResponse> GetRunAsync(string runId, CancellationToken ct) =>
            throw new NotSupportedException();
        public Task<IReadOnlyList<RunArtifact>> ListArtifactsAsync(string runId, CancellationToken ct) =>
            Task.FromResult<IReadOnlyList<RunArtifact>>(Array.Empty<RunArtifact>());
        public Task<StructuredPreviewResponse> GetStructuredPreviewAsync(string runId, int maxCells, CancellationToken ct) =>
            throw new NotSupportedException();

        public async Task<EntropyAnalyzeResponse> ComputeEntropyAsync(
            string recordingId,
            EntropyAnalyzeRequest request,
            CancellationToken cancellationToken = default)
        {
            Calls++;
            Requests.Add(request);
            if (Calls == 1 && HoldFirstRequest)
            {
                FirstRequestStarted.TrySetResult();
                await ReleaseFirstRequest.Task;
            }
            else if (Calls == 2)
            {
                SecondRequestStarted.TrySetResult();
            }
            var pe = new EntropyMetricSummaryDto(true, "valid", null, 5, 5, 0.72, 0.70, 0.75, 0.05, 0.68, 0.78);
            var se = new EntropyMetricSummaryDto(true, "valid", null, 5, 5, 0.61, 0.58, 0.64, 0.06, 0.55, 0.66);
            var ch = new EntropyChannelResultDto("O1", pe, se);
            var map = new EntropyTopomapDto("permutation_entropy", true, null, 0.4, 0.7, 0.75, 0.72,
                [new("O1", -0.3, 0.8, 0.72)], 3, 3,
                [[0.72, 0.72, 0.72], [0.72, 0.72, 0.72], [0.72, 0.72, 0.72]]);
            return new EntropyAnalyzeResponse(
                recordingId, "entropy-complexity-v1", "impl-test", "0.2.3",
                request.StartSeconds, request.StartSeconds + request.WindowSeconds, 200.0,
                10.0, 5.0, 3, 5, ["O1"], ["EOG1"], [ch], map, map with { Metric = "spectral_entropy" }, [],
                new Dictionary<string, object?> { ["effective_reference"] = "CAR" });
        }
    }

    [Fact]
    public void EntropyViewModel_FormatsTableSwitchesMetricAndExportsCsv()
    {
        var vm = new EntropyReviewAnalysisViewModel();
        var pe = new EntropyMetricSummaryDto(true, "valid", null, 5, 5, 0.72, 0.70, 0.75, 0.05, 0.68, 0.78);
        var se = new EntropyMetricSummaryDto(false, "unavailable", "NYQUIST_BELOW_SPECTRAL_BAND", 0, 5, null, null, null, null, null, null);
        var ch = new EntropyChannelResultDto("F3", pe, se);
        var map = new EntropyTopomapDto("permutation_entropy", false, "不足 4 导", null, null, null, null, [], 0, 0, []);
        vm.ApplyResponse(new EntropyAnalyzeResponse(
            "rec-ent", "entropy-complexity-v1", "impl-test", "0.2.3",
            0.0, 30.0, 64.0, 10.0, 5.0, 3, 5, ["F3"], ["EOG1"], [ch],
            map, map with { Metric = "spectral_entropy" }, []));

        Assert.True(vm.HasData);
        Assert.Single(vm.ChannelRows);
        Assert.Equal("0.720", vm.ChannelRows[0].PeMedianText);
        Assert.Equal("—", vm.ChannelRows[0].SeMedianText);
        Assert.Equal("部分有效", vm.ChannelRows[0].QualityText);

        vm.SelectedMetric = "spectral_entropy";
        Assert.Equal("spectral_entropy", vm.ActiveTopomap?.Metric);

        var csv = vm.BuildCsvContent()!;
        Assert.Contains("Channel,PE_Available,PE_Status", csv);
        Assert.Contains("F3,true,valid,,5,5,0.720000", csv);
        Assert.Contains(",false,unavailable,NYQUIST_BELOW_SPECTRAL_BAND,", csv);
    }

    [Fact]
    public void EntropyViewModel_PreservesUnavailableSelectedChannelInsteadOfShowingAnotherChannel()
    {
        var vm = new EntropyReviewAnalysisViewModel { SelectedChannel = "O1" };
        var metric = new EntropyMetricSummaryDto(true, "valid", null, 5, 5, 0.7, 0.6, 0.8, 0.2, 0.5, 0.9);
        var channel = new EntropyChannelResultDto("F3", metric, metric);
        var map = new EntropyTopomapDto("permutation_entropy", false, "不足 4 导", null, null, null, null, [], 0, 0, []);
        var response = new EntropyAnalyzeResponse(
            "rec-ent", "entropy-complexity-v1", "impl-test", "0.2.3",
            0.0, 30.0, 64.0, 10.0, 5.0, 3, 5, ["F3"], [], [channel],
            map, map with { Metric = "spectral_entropy" }, []);

        vm.ApplyResponse(response);

        Assert.Equal("O1", vm.SelectedChannel);
        Assert.Contains("O1", vm.AvailableChannels);
        Assert.Null(vm.ActiveChannelResult);
        Assert.Contains("O1", vm.StatusText);
        Assert.Contains("不在本次熵值结果", vm.StatusText);
    }

    [Fact]
    public async Task RecordingReviewViewModel_OpensEntropyPanelAndCloses()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["O1"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("O1-REF", "O1-REF", "O1", "V", true, null)], profile.Id);
        var client = new FakeEntropyAlgorithmClient();
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "ent.edf", ".edf", "sha", 200.0, 60.0, ["O1"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 60);
        await using var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/entropy-fixture",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.SeekAsync(30);

        await vm.OpenAnalysisAsync(RecordingReviewViewModel.EntropyPanelId);
        Assert.True(vm.IsEntropyAnalysisPanelOpen);
        Assert.True(vm.IsEntropySlotOpen);
        Assert.Equal(1, client.Calls);
        Assert.True(vm.EntropyAnalysis.HasData);

        await vm.CloseAnalysisAsync();
        Assert.False(vm.IsEntropyAnalysisPanelOpen);
    }

    [Fact]
    public async Task EntropyParameterChangeDuringPlaybackRequest_RunsLatestWindowAfterCancellation()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["O1"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("O1-REF", "O1-REF", "O1", "V", true, null)], profile.Id);
        var client = new FakeEntropyAlgorithmClient { HoldFirstRequest = true };
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "ent-pending.edf", ".edf", "sha", 200.0, 60.0, ["O1"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 60);
        await using var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/entropy-pending-fixture",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.SeekAsync(30);

        var opening = vm.OpenAnalysisAsync(RecordingReviewViewModel.EntropyPanelId);
        await client.FirstRequestStarted.Task.WaitAsync(TimeSpan.FromSeconds(5));
        vm.EntropyAnalysis.SelectedWindowSeconds = 30;
        client.ReleaseFirstRequest.TrySetResult();
        await opening;
        await client.SecondRequestStarted.Task.WaitAsync(TimeSpan.FromSeconds(5));

        Assert.Equal(2, client.Calls);
        Assert.Equal(30, client.Requests[1].WindowSeconds);
    }

    [Fact]
    public void IcaReviewDialog_SupportsKeepAllAndSeparatesRecommendationFromUserChoice()
    {
        var vm = new ReviewPreprocessingViewModel(
            _ => Task.FromResult(("rec-1", (string?)null, 60d)),
            () => null,
            _ => { },
            () => (0d, 10d, 1d, 50d, 50d));
        var comp0 = new IcaComponentItem(0, 0.85, null, 0.30, true, true, IclabelLabel: "eye blink", IclabelProbability: 0.92);
        var comp1 = new IcaComponentItem(1, 0.05, null, 0.40, false, false, IclabelLabel: "brain", IclabelProbability: 0.88);
        var saved = new IcaReviewDecisionRecord(1, "rec-1", "fp-1", "2026-12-14T00:00:00Z", [0], [], [], [0]);
        var inspection = new IcaInspectionResponse(
            "rec-1", "ica_infomax", 250.0, 5000, 2, ["Fp1"], "frontal_eeg_proxy", [],
            [0], [0], "fp-1", true, true, [comp0, comp1], SavedDecision: saved);

        vm.IcaComponents.Add(new IcaComponentCardViewModel(comp0, false));
        vm.IcaComponents.Add(new IcaComponentCardViewModel(comp1, false));
        Assert.Equal("眼电 92%", vm.IcaComponents[0].ScoreBadgeText);
        Assert.Equal([0], inspection.RecommendedExcludeComponents);
        Assert.Equal([], inspection.SavedDecision!.UserExcludedComponents);
    }
}
