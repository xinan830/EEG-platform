using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    private sealed class FakeDynamicConnectivityClient : IAlgorithmClient, IDynamicConnectivityClient
    {
        public int Calls { get; private set; }
        public DynamicConnectivityStatesRequest? LastRequest { get; private set; }
        public TaskCompletionSource<DynamicConnectivityStatesResponse>? PendingGate { get; set; }
        public bool IgnoreCancellation { get; set; }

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

        public async Task<DynamicConnectivityStatesResponse> ComputeDynamicConnectivityStatesAsync(
            string recordingId,
            DynamicConnectivityStatesRequest request,
            CancellationToken cancellationToken = default)
        {
            Calls++;
            LastRequest = request;
            if (PendingGate is not null)
                return IgnoreCancellation ? await PendingGate.Task : await PendingGate.Task.WaitAsync(cancellationToken);
            return BuildSampleDynamicConnectivityResponse(recordingId, request);
        }
    }

    internal static DynamicConnectivityStatesResponse BuildSampleDynamicConnectivityResponse(
        string recordingId,
        DynamicConnectivityStatesRequest request)
    {
        var s1 = new DynamicConnectivityStateSummaryDto(1, "State 1", 2, 0.5, 1, 2.0, 10.0, 0.45, 0.82, [[0.0, 0.82], [0.82, 0.0]]);
        var s2 = new DynamicConnectivityStateSummaryDto(2, "State 2", 2, 0.5, 1, 2.0, 10.0, 0.25, 0.40, [[0.0, 0.40], [0.40, 0.0]]);
        DynamicConnectivityWindowRowDto[] windows =
        [
            new(0, 0, 2000, 0.0, 10.0, 5.0, true, null, 1, "State 1", 0.45, 5, 5),
            new(1, 1000, 3000, 5.0, 15.0, 10.0, true, null, 1, "State 1", 0.44, 5, 5),
            new(2, 2000, 4000, 10.0, 20.0, 15.0, false, "REJECTED_ARTIFACT_INTERVAL", null, null, null, null, null),
            new(3, 3000, 5000, 15.0, 25.0, 20.0, true, null, 2, "State 2", 0.25, 5, 5),
            new(4, 4000, 6000, 20.0, 30.0, 25.0, true, null, 2, "State 2", 0.26, 5, 5),
        ];
        DynamicConnectivityTransitionRowDto[] trans =
        [
            new(1, "State 1", 1, [1.0, 0.0], null),
            new(2, "State 2", 1, [0.0, 1.0], null),
        ];
        return new DynamicConnectivityStatesResponse(
            recordingId, "dynamic-connectivity-states-v2", "impl-test",
            request.Metric, "去偏平方 wPLI", request.Band, "Alpha (8–13 Hz)", [8.0, 13.0],
            "dimensionless [0,1]", 200.0, request.StartSeconds, request.EndSeconds ?? 30.0,
            0.0, 30.0, request.WindowSeconds, request.StepSeconds, 10.0, 5.0, 2000, 1000,
            2, request.StandardizeEdges, 0, request.RandomSeed, 5,
            ["F3", "O1"], ["EOG1"], 5, 4, 1, 20.0, 0.8,
            [s1, s2], windows, trans, [new(2, 0.78, 4)],
            new(5, [143, 244, 345, 446, 547], [1.0, 1.0, 1.0, 1.0, 1.0], 1.0, 1.0),
            [], new Dictionary<string, object?> { ["effective_reference"] = "CAR" });
    }

    [Fact]
    public void DynamicConnectivityViewModel_SerializesFaithfullyAndExportsCsvWithoutRecomputation()
    {
        var req = new DynamicConnectivityStatesRequest(StartSeconds: 5.0, EndSeconds: 65.0, Metric: "plv", Band: "theta", StateCount: 3);
        var json = JsonSerializer.Serialize(req);
        Assert.Contains("\"start_s\":5", json);
        Assert.Contains("\"end_s\":65", json);
        Assert.Contains("\"standardize_edges\":false", json);

        var vm = new DynamicConnectivityReviewViewModel();
        // Delta band enforces >= 25s window option and auto-clamps
        Assert.Contains(vm.WindowOptions, o => o.Value >= 25.0);
        vm.SelectedBand = "delta";
        Assert.True(vm.SelectedWindowSeconds >= 25.0);

        var resp = BuildSampleDynamicConnectivityResponse("rec-dc", req);
        vm.ApplyResponse(resp);

        Assert.True(vm.HasData);
        Assert.True(vm.CanExport);
        Assert.Equal(2, vm.StateRows.Count);
        Assert.Equal(5, vm.Windows.Count);
        Assert.Contains("State 1", vm.StateMatrixTitle);

        var csv = vm.BuildCsvContent()!;
        Assert.Contains("unit=dimensionless [0,1],sfreq_hz=200,channels=F3|O1", csv);
        Assert.Contains("# provenance_json=", csv);
        Assert.Contains("[SilhouetteCandidates]", csv);
        Assert.Contains("[Stability]", csv);
        Assert.Contains("2,2000,4000,10,20,15,false,REJECTED_ARTIFACT_INTERVAL,", csv);
        Assert.Contains("State 1,F3,0,0.81999999999999995", csv);

        vm.MarkStale("updating");
        Assert.False(vm.CanExport);
        Assert.Null(vm.BuildCsvContent());
    }

    [Fact]
    public async Task RecordingReviewViewModel_OpensDynamicConnectivityAndRejectsStaleResponse()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["F3", "O1"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("F3-REF", "F3-REF", "F3", "V", true, null), new("O1-REF", "O1-REF", "O1", "V", true, null)], profile.Id);
        var client = new FakeDynamicConnectivityClient();
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "dc.edf", ".edf", "sha", 200.0, 60.0, ["F3", "O1"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 60);
        await using var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/dc-fixture",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.SeekAsync(30);
        vm.DynamicConnectivityAnalysis.SelectedIntervalSeconds = 60;

        await vm.OpenAnalysisAsync(RecordingReviewViewModel.DynamicConnectivityPanelId);
        Assert.True(vm.IsDynamicConnectivityAnalysisPanelOpen);
        Assert.True(vm.IsDynamicConnectivitySlotOpen);
        Assert.True(vm.DynamicConnectivityAnalysis.HasData);
        Assert.Equal("wpli", vm.DynamicConnectivityAnalysis.LatestResponse!.Metric);

        // Start a slow request A, then supersede it with metric B + forceRefresh while A is in flight
        var gateA = new TaskCompletionSource<DynamicConnectivityStatesResponse>();
        var gateB = new TaskCompletionSource<DynamicConnectivityStatesResponse>();
        client.IgnoreCancellation = true;
        client.PendingGate = null;
        var slot = vm.GetOpenSlot(RecordingReviewViewModel.DynamicConnectivityPanelId)!;

        // First slow request (metric=coherence)
        client.PendingGate = gateA;
        vm.DynamicConnectivityAnalysis.SelectedMetric = "coherence";
        Assert.False(vm.DynamicConnectivityAnalysis.CanExport); // immediately, before debounce or HTTP
        var taskA = vm.RefreshDynamicConnectivitySlotAsync(slot, debounce: false, forceRefresh: false);
        await WaitForDynamicConnectivityAsync(() => client.Calls >= 2);
        Assert.False(vm.DynamicConnectivityAnalysis.CanExport); // stale while in flight

        // Supersede with request B (metric=plv, forceRefresh=true)
        client.PendingGate = gateB;
        vm.DynamicConnectivityAnalysis.SelectedMetric = "plv";
        var taskB = vm.RefreshDynamicConnectivitySlotAsync(slot, debounce: false, forceRefresh: true);

        // B must start even if the superseded transport never acknowledges cancellation.
        await taskA.WaitAsync(TimeSpan.FromSeconds(3));
        await WaitForDynamicConnectivityAsync(() => client.Calls >= 3);
        gateA.SetResult(BuildSampleDynamicConnectivityResponse(registered.Id,
            new DynamicConnectivityStatesRequest(Metric: "coherence")));


        gateB.SetResult(BuildSampleDynamicConnectivityResponse(registered.Id,
            new DynamicConnectivityStatesRequest(Metric: "plv")));
        await taskB;
        await WaitForDynamicConnectivityAsync(() => vm.DynamicConnectivityAnalysis.CanExport);

        Assert.Equal("plv", vm.DynamicConnectivityAnalysis.LatestResponse!.Metric);
        Assert.True(vm.DynamicConnectivityAnalysis.CanExport);

        // An unchanged refresh may reuse the current result after identity validation.
        client.PendingGate = null;
        var previousCalls = client.Calls;
        await vm.RefreshDynamicConnectivitySlotAsync(slot);
        Assert.Equal(previousCalls, client.Calls);
        Assert.True(vm.DynamicConnectivityAnalysis.CanExport);

        // Cancellation during debounce must not make old data exportable again.
        using var cancellation = new CancellationTokenSource();
        var waiting = vm.RefreshDynamicConnectivitySlotAsync(slot, debounce: true, forceRefresh: true,
            externalToken: cancellation.Token);
        Assert.False(vm.DynamicConnectivityAnalysis.CanExport);
        cancellation.Cancel();
        await waiting;
        Assert.False(vm.DynamicConnectivityAnalysis.CanExport);
        Assert.Null(vm.DynamicConnectivityAnalysis.BuildCsvContent());

        await vm.RefreshDynamicConnectivitySlotAsync(slot, forceRefresh: true);
        Assert.True(vm.DynamicConnectivityAnalysis.CanExport);

        // Shared scientific-input invalidation must disable export synchronously.
        vm.TryCancelStandaloneRequest(slot);
        Assert.False(vm.DynamicConnectivityAnalysis.CanExport);

        await vm.CloseAnalysisAsync();
        Assert.False(vm.IsDynamicConnectivityAnalysisPanelOpen);
    }

    private static async Task WaitForDynamicConnectivityAsync(Func<bool> condition)
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(5));
        while (!condition()) await Task.Delay(10, timeout.Token);
    }
}
