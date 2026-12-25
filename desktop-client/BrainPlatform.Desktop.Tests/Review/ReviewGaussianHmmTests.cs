using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    private sealed class FakeGaussianHmmClient : IAlgorithmClient, IGaussianHmmClient
    {
        public int Calls { get; private set; }
        public GaussianHmmAnalyzeRequest? LastRequest { get; private set; }
        public TaskCompletionSource<GaussianHmmAnalyzeResponse>? PendingGate { get; set; }
        public bool IgnoreCancellation { get; set; }
        public CancellationToken LastToken { get; private set; }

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

        public async Task<GaussianHmmAnalyzeResponse> AnalyzeGaussianHmmAsync(
            string recordingId,
            GaussianHmmAnalyzeRequest request,
            CancellationToken cancellationToken = default)
        {
            Calls++;
            LastRequest = request;
            LastToken = cancellationToken;
            var gate = PendingGate;
            if (gate is not null)
                return IgnoreCancellation ? await gate.Task : await gate.Task.WaitAsync(cancellationToken);
            return BuildSampleGaussianHmmResponse(recordingId, request);
        }
    }

    internal static GaussianHmmAnalyzeResponse BuildSampleGaussianHmmResponse(
        string recordingId,
        GaussianHmmAnalyzeRequest request)
    {
        var topo = new EnvelopeCapTopomapDto(false, "空间覆盖不足", 0.0, 0.0, 0.0, 0.0, [], 0, 0, []);
        var s1 = new GaussianHmmStateSummaryDto(1, "HMM 1", 2, 0.5, 1, 10.0, 0.2, 8.5, 12.0, [12.0, 5.0], [1.0, -1.0], [0.4, 0.2], topo);
        var s2 = new GaussianHmmStateSummaryDto(2, "HMM 2", 2, 0.5, 1, 10.0, 0.2, 6.5, 9.0, [4.0, 9.0], [-1.0, 1.0], [0.2, 0.5], topo);
        GaussianHmmBinRowDto[] bins =
        [
            new(0, 0, 20, 0.0, 0.1, 0.05, true, null, 1, "HMM 1", 0.95),
            new(1, 20, 40, 0.1, 0.2, 0.15, true, null, 1, "HMM 1", 0.92),
            new(2, 40, 60, 0.2, 0.3, 0.25, false, "RUN_TOO_SHORT_FOR_HMM", null, null, null),
            new(3, 60, 80, 0.3, 0.4, 0.35, true, null, 2, "HMM 2", 0.90),
            new(4, 80, 100, 0.4, 0.5, 0.45, true, null, 2, "HMM 2", 0.93),
        ];
        GaussianHmmTransitionRowDto[] learned =
        [
            new(1, "HMM 1", null, [0.9, 0.1], null),
            new(2, "HMM 2", null, [0.1, 0.9], null),
        ];
        GaussianHmmTransitionRowDto[] empirical =
        [
            new(1, "HMM 1", 1, [1.0, 0.0], null),
            new(2, "HMM 2", 1, [0.0, 1.0], null),
        ];
        return new GaussianHmmAnalyzeResponse(
            recordingId, "eeg-gaussian-hmm-v1", "observation_space_gaussian_hmm_not_tde_hmm", "impl-test", "0.3.3",
            request.Band, "Alpha (8–13 Hz)", [8.0, 13.0],
            "µV", 200.0, request.StartSeconds, request.EndSeconds ?? 0.5,
            0.0, 0.5, request.EnvelopeBinMs, 0.1, 20, 100, 0.5,
            request.StandardizeMode, request.CovarianceType, 2, 0, request.RandomSeed, 5,
            ["F3", "O1"], ["EOG1"], 5, 4, 1, 2, 0.4, 0.8,
            false, "空间覆盖不足",
            new(true, 18, -120.5, 11, 263.0, 278.2, 5, 5, 42),
            [s1, s2], bins, learned, empirical, [new(2, 11, -120.5, 263.0, 278.2)],
            new(5, 5, [42, 143, 244, 345, 446], [1.0, 1.0, 1.0, 1.0, 1.0], 1.0, 1.0),
            [], new Dictionary<string, object?> { ["effective_reference"] = "CAR" });
    }

    [Fact]
    public void GaussianHmmViewModel_SerializesFaithfullyAndExportsLosslessCsv()
    {
        var req = new GaussianHmmAnalyzeRequest(StartSeconds: 5.0, EndSeconds: 65.0, Band: "beta", CovarianceType: "spherical", StateCount: 3);
        var json = JsonSerializer.Serialize(req);
        Assert.Contains("\"n_iter\":500", json);
        Assert.Contains("\"n_iter\":200", JsonSerializer.Serialize(req with { NIter = 200 }));
        Assert.Contains("\"covariance_type\":\"spherical\"", json);
        Assert.Contains("\"band\":\"beta\"", json);

        var vm = new GaussianHmmReviewViewModel();
        var resp = BuildSampleGaussianHmmResponse("rec-hmm", req);
        vm.ApplyResponse(resp);

        Assert.True(vm.HasData);
        Assert.True(vm.CanExport);
        Assert.Equal(2, vm.StateRows.Count);
        Assert.Equal(2, vm.LearnedTransitionRows.Count);
        Assert.Equal(2, vm.EmpiricalTransitionRows.Count);

        var csv = vm.BuildCsvContent()!;
        Assert.Contains("algorithm=eeg-gaussian-hmm-v1,model_family=observation_space_gaussian_hmm_not_tde_hmm,hmmlearn=0.3.3", csv);
        Assert.Contains("# provenance_json=", csv);
        Assert.Contains("[LearnedTransitions]", csv);
        Assert.Contains("[EmpiricalTransitions]", csv);
        Assert.Contains("[CandidateKDiagnostics]", csv);
        Assert.Contains("2,40,60,0.20000000000000001,0.29999999999999999,0.25,false,RUN_TOO_SHORT_FOR_HMM,", csv);
        Assert.Contains("HMM 1,F3,12,1,0.40000000000000002", csv);

        vm.MarkStale("updating");
        Assert.False(vm.CanExport);
        Assert.Null(vm.BuildCsvContent());
    }

    [Fact]
    public void GaussianHmmViewModel_NullEmissionsRemainUnavailableInJsonAndCsv()
    {
        var sample = BuildSampleGaussianHmmResponse("rec-hmm", new());
        var state = sample.States[0] with
        {
            EmissionMeanUv = [12.0, null],
            EmissionMeanZ = [1.0, null],
            EmissionVarUv2 = [0.4, null],
        };
        var response = sample with { States = [state, sample.States[1]] };
        var json = JsonSerializer.Serialize(response);
        Assert.Contains("\"emission_mean_uv\":[12,null]", json);
        var parsed = JsonSerializer.Deserialize<GaussianHmmAnalyzeResponse>(json)!;
        Assert.Null(parsed.States[0].EmissionMeanUv[1]);
        var vm = new GaussianHmmReviewViewModel();
        vm.ApplyResponse(parsed);
        Assert.Contains("HMM 1,O1,,,", vm.BuildCsvContent());
    }

    [Fact]
    public async Task RecordingReviewViewModel_OpensGaussianHmmAndRejectsStaleResponse()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["F3", "O1"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("F3-REF", "F3-REF", "F3", "V", true, null), new("O1-REF", "O1-REF", "O1", "V", true, null)], profile.Id);
        var client = new FakeGaussianHmmClient();
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "hmm.edf", ".edf", "sha", 200.0, 60.0, ["F3", "O1"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 60);
        await using var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/hmm-fixture",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.SeekAsync(30);
        vm.GaussianHmmAnalysis.SelectedIntervalSeconds = 60;

        await vm.OpenAnalysisAsync(RecordingReviewViewModel.GaussianHmmPanelId);
        Assert.True(vm.IsGaussianHmmAnalysisPanelOpen);
        Assert.True(vm.IsGaussianHmmSlotOpen);
        Assert.True(vm.GaussianHmmAnalysis.HasData);
        Assert.Equal("diag", vm.GaussianHmmAnalysis.LatestResponse!.CovarianceType);

        var gateA = new TaskCompletionSource<GaussianHmmAnalyzeResponse>();
        var gateB = new TaskCompletionSource<GaussianHmmAnalyzeResponse>();
        var slot = vm.GetOpenSlot(RecordingReviewViewModel.GaussianHmmPanelId)!;
        client.IgnoreCancellation = true;

        client.PendingGate = gateA;
        vm.GaussianHmmAnalysis.SelectedCovarianceType = "spherical";
        Assert.False(vm.GaussianHmmAnalysis.CanExport); // Before debounce or backend entry.
        var taskA = vm.RefreshGaussianHmmSlotAsync(slot, debounce: false, forceRefresh: false);
        await WaitForGaussianHmmAsync(() => client.Calls >= 2);
        var tokenA = client.LastToken;
        Assert.False(vm.GaussianHmmAnalysis.CanExport);

        client.PendingGate = gateB;
        vm.GaussianHmmAnalysis.SelectedCovarianceType = "full";
        var taskB = vm.RefreshGaussianHmmSlotAsync(slot, debounce: false, forceRefresh: true);
        Assert.True(tokenA.IsCancellationRequested);
        Assert.False(gateA.Task.IsCompleted); // The backend really ignores cancellation.

        gateA.SetResult(BuildSampleGaussianHmmResponse(registered.Id, new GaussianHmmAnalyzeRequest(CovarianceType: "spherical")));
        await taskA;
        await WaitForGaussianHmmAsync(() => client.Calls >= 3);
        Assert.Equal("diag", vm.GaussianHmmAnalysis.LatestResponse!.CovarianceType);
        Assert.False(vm.GaussianHmmAnalysis.CanExport);

        gateB.SetResult(BuildSampleGaussianHmmResponse(registered.Id, new GaussianHmmAnalyzeRequest(CovarianceType: "full")));
        await taskB;
        await WaitForGaussianHmmAsync(() => vm.GaussianHmmAnalysis.CanExport);

        Assert.Equal("full", vm.GaussianHmmAnalysis.LatestResponse!.CovarianceType);
        Assert.True(vm.GaussianHmmAnalysis.CanExport);

        // Exact unchanged requests can reuse verified current data.
        client.PendingGate = null;
        var previousCalls = client.Calls;
        await vm.RefreshGaussianHmmSlotAsync(slot);
        Assert.Equal(previousCalls, client.Calls);
        Assert.True(vm.GaussianHmmAnalysis.CanExport);

        using var cancellation = new CancellationTokenSource();
        var waiting = vm.RefreshGaussianHmmSlotAsync(slot, debounce: true, forceRefresh: true,
            externalToken: cancellation.Token);
        Assert.False(vm.GaussianHmmAnalysis.CanExport);
        cancellation.Cancel();
        await waiting;
        Assert.False(vm.GaussianHmmAnalysis.CanExport);
        Assert.Null(vm.GaussianHmmAnalysis.BuildCsvContent());
        Assert.Equal(previousCalls, client.Calls);

        await vm.RefreshGaussianHmmSlotAsync(slot, forceRefresh: true);
        vm.GaussianHmmAnalysis.RandomSeed = 43;
        Assert.False(vm.GaussianHmmAnalysis.CanExport);
        await WaitForGaussianHmmAsync(() => client.LastRequest?.RandomSeed == 43 && vm.GaussianHmmAnalysis.CanExport);
        Assert.Equal(43, vm.GaussianHmmAnalysis.LatestResponse!.RandomSeed);

        vm.TryCancelStandaloneRequest(slot);
        Assert.False(vm.GaussianHmmAnalysis.CanExport);
        Assert.Null(vm.GaussianHmmAnalysis.BuildCsvContent());
        await vm.RefreshGaussianHmmSlotAsync(slot, forceRefresh: true);

        // A response arriving after closure cannot resurrect the panel or export.
        var gateC = new TaskCompletionSource<GaussianHmmAnalyzeResponse>();
        client.PendingGate = gateC;
        var finalRequest = vm.RefreshGaussianHmmSlotAsync(slot, forceRefresh: true);
        var closing = vm.CloseAnalysisAsync();
        gateC.SetResult(BuildSampleGaussianHmmResponse(registered.Id, client.LastRequest!));
        await finalRequest;
        await closing;
        Assert.False(vm.IsGaussianHmmAnalysisPanelOpen);
        Assert.False(vm.GaussianHmmAnalysis.HasData);
        Assert.False(vm.GaussianHmmAnalysis.CanExport);
    }

    private static async Task WaitForGaussianHmmAsync(Func<bool> condition)
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(5));
        while (!condition()) await Task.Delay(10, timeout.Token);
    }
}
