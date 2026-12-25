using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    private sealed class FakeEnvelopeCapClient : IAlgorithmClient, IEnvelopeCapClient
    {
        public int Calls { get; private set; }
        public EnvelopeCapAnalyzeRequest? LastRequest { get; private set; }
        public TaskCompletionSource<EnvelopeCapAnalyzeResponse>? PendingGate { get; set; }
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

        public async Task<EnvelopeCapAnalyzeResponse> AnalyzeEnvelopeCapAsync(
            string recordingId,
            EnvelopeCapAnalyzeRequest request,
            CancellationToken cancellationToken = default)
        {
            Calls++;
            LastRequest = request;
            LastToken = cancellationToken;
            if (PendingGate is { } gate)
                return IgnoreCancellation ? await gate.Task : await gate.Task.WaitAsync(cancellationToken);
            return BuildSampleEnvelopeCapResponse(recordingId, request);
        }
    }

    internal static EnvelopeCapAnalyzeResponse BuildSampleEnvelopeCapResponse(
        string recordingId,
        EnvelopeCapAnalyzeRequest request)
    {
        var topo = new EnvelopeCapTopomapDto(false, "空间覆盖不足", 0.0, 0.0, 0.0, 0.0, [], 0, 0, []);
        var s1 = new EnvelopeCapStateSummaryDto(1, "CAP 1", 2, 0.5, 1, 10.0, 0.2, 8.5, 12.0, [12.0, 5.0], [1.0, -1.0], topo);
        var s2 = new EnvelopeCapStateSummaryDto(2, "CAP 2", 2, 0.5, 1, 10.0, 0.2, 6.5, 9.0, [4.0, 9.0], [-1.0, 1.0], topo);
        EnvelopeCapBinRowDto[] bins =
        [
            new(0, 0, 20, 0.0, 0.1, 0.05, true, null, 1, "CAP 1", 3.5),
            new(1, 20, 40, 0.1, 0.2, 0.15, true, null, 1, "CAP 1", 3.4),
            new(2, 40, 60, 0.2, 0.3, 0.25, false, "EDGE_TRIMMED", null, null, null),
            new(3, 60, 80, 0.3, 0.4, 0.35, true, null, 2, "CAP 2", 2.5),
            new(4, 80, 100, 0.4, 0.5, 0.45, true, null, 2, "CAP 2", 2.6),
        ];
        EnvelopeCapTransitionRowDto[] trans =
        [
            new(1, "CAP 1", 1, [1.0, 0.0], null),
            new(2, "CAP 2", 1, [0.0, 1.0], null),
        ];
        return new EnvelopeCapAnalyzeResponse(
            recordingId, "exploratory-envelope-cap-v1", "impl-test",
            request.Band, "Alpha (8–13 Hz)", [8.0, 13.0],
            "µV", 200.0, request.StartSeconds, request.EndSeconds ?? 0.5,
            0.0, 0.5, request.EnvelopeBinMs, 0.1, 20, 100, 0.5,
            request.StandardizeMode, request.FrameSelectionMode, null, null,
            2, 0, request.RandomSeed, 5,
            ["F3", "O1"], ["EOG1"], 5, 4, 1, 0.4, 0.8,
            false, "空间覆盖不足",
            [s1, s2], bins, trans, [new(2, 0.81, 4)],
            new(5, [143, 244, 345, 446, 547], [1.0, 1.0, 1.0, 1.0, 1.0], 1.0, 1.0),
            [], new Dictionary<string, object?> { ["effective_reference"] = "CAR" });
    }

    [Fact]
    public void EnvelopeCapViewModel_SerializesFaithfullyAndExportsLosslessCsv()
    {
        var req = new EnvelopeCapAnalyzeRequest(StartSeconds: 5.0, EndSeconds: 65.0, Band: "beta", EnvelopeBinMs: 250.0, StateCount: 3);
        var json = JsonSerializer.Serialize(req);
        Assert.Contains("\"band\":\"beta\"", json);
        Assert.Contains("\"envelope_bin_ms\":250", json);

        var vm = new EnvelopeCapReviewViewModel();
        var resp = BuildSampleEnvelopeCapResponse("rec-cap", req);
        vm.ApplyResponse(resp);

        Assert.True(vm.HasData);
        Assert.True(vm.CanExport);
        Assert.Equal(2, vm.StateRows.Count);
        Assert.Contains(vm.DiagnosticRows, d => d.Name == "地形图门禁");

        var csv = vm.BuildCsvContent()!;
        Assert.Contains("algorithm=exploratory-envelope-cap-v1", csv);
        Assert.Contains("# provenance_json=", csv);
        Assert.Contains("[SilhouetteCandidates]", csv);
        Assert.Contains("[Stability]", csv);
        Assert.Contains("2,40,60,0.20000000000000001,0.29999999999999999,0.25,false,EDGE_TRIMMED,", csv);
        Assert.Contains("CAP 1,F3,12,1", csv);

        vm.MarkStale("updating");
        Assert.False(vm.CanExport);
        Assert.Null(vm.BuildCsvContent());
    }

    [Fact]
    public async Task RecordingReviewViewModel_OpensEnvelopeCapAndRejectsStaleResponse()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["F3", "O1"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("F3-REF", "F3-REF", "F3", "V", true, null), new("O1-REF", "O1-REF", "O1", "V", true, null)], profile.Id);
        var client = new FakeEnvelopeCapClient();
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "cap.edf", ".edf", "sha", 200.0, 60.0, ["F3", "O1"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 60);
        await using var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/cap-fixture",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.SeekAsync(30);
        vm.EnvelopeCapAnalysis.SelectedIntervalSeconds = 60;

        await vm.OpenAnalysisAsync(RecordingReviewViewModel.EnvelopeCapPanelId);
        Assert.True(vm.IsEnvelopeCapAnalysisPanelOpen);
        Assert.True(vm.IsEnvelopeCapSlotOpen);
        Assert.True(vm.EnvelopeCapAnalysis.HasData);
        Assert.Equal("alpha", vm.EnvelopeCapAnalysis.LatestResponse!.Band);

        var gateA = new TaskCompletionSource<EnvelopeCapAnalyzeResponse>();
        var gateB = new TaskCompletionSource<EnvelopeCapAnalyzeResponse>();
        var slot = vm.GetOpenSlot(RecordingReviewViewModel.EnvelopeCapPanelId)!;
        client.IgnoreCancellation = true;

        client.PendingGate = gateA;
        vm.EnvelopeCapAnalysis.SelectedBand = "theta";
        Assert.False(vm.EnvelopeCapAnalysis.CanExport); // Before debounce or backend entry.
        var taskA = vm.RefreshEnvelopeCapSlotAsync(slot, debounce: false, forceRefresh: false);
        await WaitForEnvelopeCapAsync(() => client.Calls >= 2);
        var tokenA = client.LastToken;
        Assert.False(vm.EnvelopeCapAnalysis.CanExport);

        client.PendingGate = gateB;
        vm.EnvelopeCapAnalysis.SelectedBand = "beta";
        var taskB = vm.RefreshEnvelopeCapSlotAsync(slot, debounce: false, forceRefresh: true);
        Assert.True(tokenA.IsCancellationRequested);
        Assert.False(gateA.Task.IsCompleted); // The backend really ignores cancellation.

        gateA.SetResult(BuildSampleEnvelopeCapResponse(registered.Id, new EnvelopeCapAnalyzeRequest(Band: "theta")));
        await taskA;
        await WaitForEnvelopeCapAsync(() => client.Calls >= 3);
        Assert.Equal("alpha", vm.EnvelopeCapAnalysis.LatestResponse!.Band);
        Assert.False(vm.EnvelopeCapAnalysis.CanExport);

        gateB.SetResult(BuildSampleEnvelopeCapResponse(registered.Id, new EnvelopeCapAnalyzeRequest(Band: "beta")));
        await taskB;
        await WaitForEnvelopeCapAsync(() => vm.EnvelopeCapAnalysis.CanExport);

        Assert.Equal("beta", vm.EnvelopeCapAnalysis.LatestResponse!.Band);
        Assert.True(vm.EnvelopeCapAnalysis.CanExport);

        // Exact unchanged requests can reuse verified current data.
        client.PendingGate = null;
        var previousCalls = client.Calls;
        await vm.RefreshEnvelopeCapSlotAsync(slot);
        Assert.Equal(previousCalls, client.Calls);
        Assert.True(vm.EnvelopeCapAnalysis.CanExport);

        using var cancellation = new CancellationTokenSource();
        var waiting = vm.RefreshEnvelopeCapSlotAsync(slot, debounce: true, forceRefresh: true,
            externalToken: cancellation.Token);
        Assert.False(vm.EnvelopeCapAnalysis.CanExport);
        cancellation.Cancel();
        await waiting;
        Assert.False(vm.EnvelopeCapAnalysis.CanExport);
        Assert.Null(vm.EnvelopeCapAnalysis.BuildCsvContent());
        Assert.Equal(previousCalls, client.Calls);

        await vm.RefreshEnvelopeCapSlotAsync(slot, forceRefresh: true);
        vm.EnvelopeCapAnalysis.RandomSeed = 43;
        Assert.False(vm.EnvelopeCapAnalysis.CanExport);
        await WaitForEnvelopeCapAsync(() => client.LastRequest?.RandomSeed == 43 && vm.EnvelopeCapAnalysis.CanExport);
        Assert.Equal(43, vm.EnvelopeCapAnalysis.LatestResponse!.RandomSeed);

        vm.TryCancelStandaloneRequest(slot);
        Assert.False(vm.EnvelopeCapAnalysis.CanExport);
        Assert.Null(vm.EnvelopeCapAnalysis.BuildCsvContent());
        await vm.RefreshEnvelopeCapSlotAsync(slot, forceRefresh: true);

        // A response arriving after closure cannot resurrect the panel or export.
        var gateC = new TaskCompletionSource<EnvelopeCapAnalyzeResponse>();
        client.PendingGate = gateC;
        var finalRequest = vm.RefreshEnvelopeCapSlotAsync(slot, forceRefresh: true);
        var closing = vm.CloseAnalysisAsync();
        gateC.SetResult(BuildSampleEnvelopeCapResponse(registered.Id, client.LastRequest!));
        await finalRequest;
        await closing;
        Assert.False(vm.IsEnvelopeCapAnalysisPanelOpen);
        Assert.False(vm.EnvelopeCapAnalysis.HasData);
        Assert.False(vm.EnvelopeCapAnalysis.CanExport);
    }

    private static async Task WaitForEnvelopeCapAsync(Func<bool> condition)
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(5));
        while (!condition()) await Task.Delay(10, timeout.Token);
    }
}
