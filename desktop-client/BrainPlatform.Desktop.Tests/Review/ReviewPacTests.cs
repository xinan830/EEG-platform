using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Data;
using System.Windows.Threading;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    private sealed class FakePacAlgorithmClient : IAlgorithmClient, IPacClient
    {
        public int Calls { get; private set; }
        public List<PacAnalyzeRequest> Requests { get; } = [];
        public Func<string, PacAnalyzeRequest, CancellationToken, Task<PacAnalyzeResponse>>? Handler { get; set; }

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

        public Task<PacAnalyzeResponse> ComputePacAsync(
            string recordingId,
            PacAnalyzeRequest request,
            CancellationToken cancellationToken = default)
        {
            Calls++;
            Requests.Add(request);
            return Handler?.Invoke(recordingId, request, cancellationToken)
                ?? Task.FromResult(Response(recordingId, request));
        }

        public static PacAnalyzeResponse Response(string recordingId, PacAnalyzeRequest request)
        {
            var ch = new PacChannelResultDto(
                "O1",
                [[0.042, 0.004], [null, 0.008]],
                [[0.005, 0.400], [null, 0.250]],
                [[0.015, 0.400], [null, 0.375]],
                [[true, false], [false, false]],
                [[null, null], ["PHASE_AMP_BAND_OVERLAP", null]],
                6.0, 20.0, 0.042, 0.005, 0.015, true,
                Enumerable.Repeat(1.0 / 18.0, 18).ToArray(),
                3, 4, [["ok", "ok"], ["mi_unavailable", "ok"]], 3);
            return new PacAnalyzeResponse(
                recordingId, "pac-tort-mi-v2", "impl-test",
                request.StartSeconds, request.StartSeconds + request.WindowSeconds, 200.0,
                [6.0, 10.0], [20.0, 32.0], 18, request.SurrogateCount, request.RandomSeed, 0.05, 3,
                ["O1"], ["O1", "F3"], ["EOG1"], [ch], [],
                new Dictionary<string, object?> { ["effective_reference"] = "CAR", ["filter_order"] = 4, ["source_sha256"] = "sha" });
        }
    }

    [Fact]
    public void PacViewModel_SeparatesEffectSizeFromSignificanceAndExportsCsv()
    {
        var vm = new PacReviewAnalysisViewModel();
        var ch = new PacChannelResultDto(
            "O1",
            [[0.042, 0.004], [null, 0.008]],
            [[0.005, 0.400], [null, 0.250]],
            [[0.015, 0.400], [null, 0.375]],
            [[true, false], [false, false]],
            [[null, null], ["PHASE_AMP_BAND_OVERLAP", null]],
            6.0, 20.0, 0.042, 0.005, 0.015, true,
            Enumerable.Repeat(1.0 / 18.0, 18).ToArray(),
            3, 4, [["ok", "ok"], ["mi_unavailable", "ok"]], 3);
        vm.ApplyResponse(new PacAnalyzeResponse(
            "rec-pac", "pac-tort-mi-v2", "impl-test", 0.0, 30.0, 200.0,
            [6.0, 10.0], [20.0, 32.0], 18, 200, 42, 0.05, 3,
            ["O1"], ["O1"], ["EOG1"], [ch], []));

        Assert.True(vm.HasData);
        Assert.Equal(0, vm.SelectedPhaseIndex);
        Assert.Equal(0, vm.SelectedAmpIndex);
        Assert.Contains(vm.DetailRows, r => r.Name.Contains("Tort MI") && r.Value == "0.042000");
        Assert.Contains(vm.DetailRows, r => r.Name.Contains("BH-FDR") && r.Value.Contains("q < α 显著"));

        // Selecting unavailable overlapping cell shows structured reason rather than 0
        vm.SelectCell(1, 0);
        Assert.Contains(vm.DetailRows, r => r.Name.Contains("Tort MI") && r.Value.Contains("频带重叠"));

        var csv = vm.BuildCsvContent()!;
        Assert.Contains("Channel,PhaseFreqHz,AmpFreqHz,MI,PValue,QValue,SignificantFDR,UnavailableReason", csv);
        Assert.Contains("O1,6.00,20.00,0.042,0.005,0.015,true,", csv);
        Assert.Contains("O1,10.00,20.00,,,,false,PHASE_AMP_BAND_OVERLAP", csv);
    }

    [Fact]
    public void PacViewModel_DoesNotDisplayAnotherChannelsResultAndExportsInferenceProvenance()
    {
        var vm = new PacReviewAnalysisViewModel();
        var response = FakePacAlgorithmClient.Response("recording", new PacAnalyzeRequest());
        var channel = response.Channels[0] with
        {
            MiMatrix = [[1.5103293687561507e-6, 0.004], [null, 0.008]],
            PValueMatrix = [[null, 0.4], [null, 0.25]],
            InferenceStatusMatrix = [["insufficient_segment_length", "ok"], ["mi_unavailable", "ok"]],
        };
        vm.ApplyResponse(response with { Channels = [channel] });
        Assert.Contains(vm.DetailRows, row => row.Value.Contains("片段过短"));
        var csv = vm.BuildCsvContent()!;
        Assert.Contains("response_metadata_json=", csv);
        Assert.Contains("filter_order", csv);
        Assert.Contains("source_sha256", csv);
        Assert.Contains("InferenceStatus", csv);
        Assert.Contains("1.5103293687561507E-06", csv);
        Assert.Contains("insufficient_segment_length", csv);
        vm.SelectedChannel = "F3";
        Assert.Null(vm.ActiveChannelResult);
        Assert.Empty(vm.DetailRows);
        vm.PrepareForMontage("new-montage");
        Assert.Equal("F3", vm.SelectedChannel);
    }

    [Fact]
    public void PacViewModel_PreservesSelectedChannelWhenResponseDoesNotContainIt()
    {
        var vm = new PacReviewAnalysisViewModel { SelectedChannel = "F4-REF" };
        var response = FakePacAlgorithmClient.Response("recording", new PacAnalyzeRequest());

        vm.ApplyResponse(response);

        Assert.Equal("F4-REF", vm.SelectedChannel);
        Assert.Contains("F4-REF", vm.AvailableChannels);
        Assert.Null(vm.ActiveChannelResult);
        Assert.Contains("F4-REF", vm.StatusText);
        Assert.Contains("未包含", vm.StatusText);

        vm.SetCalculationError("PAC 计算失败：请求通道不可用");
        Assert.Equal("F4-REF", vm.SelectedChannel);
        Assert.Contains("O1", vm.AvailableChannels);
        Assert.False(vm.HasData);
    }

    [Fact]
    public void PacChannelComboBinding_KeepsSelectionAcrossResponseOptionRefresh()
    {
        Exception? failure = null;
        var thread = new Thread(() =>
        {
            try
            {
                var vm = new PacReviewAnalysisViewModel();
                var combo = new ComboBox();
                combo.SetBinding(ItemsControl.ItemsSourceProperty, new Binding(nameof(vm.AvailableChannels)) { Source = vm });
                combo.SetBinding(Selector.SelectedValueProperty, new Binding(nameof(vm.SelectedChannel))
                {
                    Source = vm,
                    Mode = BindingMode.TwoWay,
                    UpdateSourceTrigger = UpdateSourceTrigger.PropertyChanged,
                });

                var first = FakePacAlgorithmClient.Response("recording", new PacAnalyzeRequest());
                vm.ApplyResponse(first);
                Dispatcher.CurrentDispatcher.Invoke(() => { }, DispatcherPriority.DataBind);
                Assert.Equal("O1", combo.SelectedValue);

                var secondChannel = first.Channels[0] with { Channel = "F3" };
                vm.ApplyResponse(first with
                {
                    ChannelNames = ["F3"],
                    AvailableCorticalChannels = ["F3"],
                    Channels = [secondChannel],
                });
                Dispatcher.CurrentDispatcher.Invoke(() => { }, DispatcherPriority.DataBind);

                Assert.Equal("O1", vm.SelectedChannel);
                Assert.Equal("O1", combo.SelectedValue);
                Assert.Contains("O1", vm.AvailableChannels);
                Assert.Null(vm.ActiveChannelResult);
            }
            catch (Exception ex)
            {
                failure = ex;
            }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();

        Assert.Null(failure);
    }

    private static async Task<RecordingReviewViewModel> CreatePacReviewAsync(FakePacAlgorithmClient client)
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["O1"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("O1-REF", "O1-REF", "O1", "V", true, null)], profile.Id);
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(Guid.NewGuid().ToString("N"), "pac.edf", ".edf", "sha",
            200, 60, ["O1"], "r1", [montage]);
        var vm = new RecordingReviewViewModel(new FakeReader(Manifest(configuration), 60), catalog,
            recordingDirectory: "_temp/pac-fixture", analysisCoordinators: [coordinator],
            algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.SeekAsync(30);
        return vm;
    }

    [Fact]
    public async Task PacManualRefreshDuringPlaybackRequestIsRetainedAndRejectsStaleResponse()
    {
        var client = new FakePacAlgorithmClient();
        await using var vm = await CreatePacReviewAsync(client);
        await vm.OpenAnalysisAsync(RecordingReviewViewModel.PacPanelId);
        Assert.Equal("selected", client.Requests[0].ChannelScope);
        var slot = vm.OpenAnalysisSlots.Single(s => s.IsPac);
        var old = new TaskCompletionSource<PacAnalyzeResponse>(TaskCreationOptions.RunContinuationsAsynchronously);
        client.Handler = (id, request, token) => old.Task; // Deliberately ignores cancellation.
        var playback = vm.RefreshPacSlotAsync(slot, playbackAdvance: true, forceRefresh: true);
        vm.PacAnalysis.SelectedSurrogateCount = 100;
        Assert.False(vm.PacAnalysis.HasData);
        client.Handler = null;
        old.SetResult(FakePacAlgorithmClient.Response("stale", new PacAnalyzeRequest()));
        await playback;
        for (var i = 0; i < 200 && !vm.PacAnalysis.HasData; i++) await Task.Delay(5);
        Assert.Equal(3, client.Calls);
        Assert.Equal(100, client.Requests[^1].SurrogateCount);
        Assert.Contains("Surrogate=100", vm.PacAnalysis.ProvenanceSummaryText);
        Assert.DoesNotContain("stale", vm.PacAnalysis.BuildCsvContent());
    }

    [Fact]
    public async Task PacCloseDuringRequestDiscardsDelayedResponse()
    {
        var client = new FakePacAlgorithmClient();
        await using var vm = await CreatePacReviewAsync(client);
        await vm.OpenAnalysisAsync(RecordingReviewViewModel.PacPanelId);
        var slot = vm.OpenAnalysisSlots.Single(s => s.IsPac);
        var old = new TaskCompletionSource<PacAnalyzeResponse>(TaskCreationOptions.RunContinuationsAsynchronously);
        client.Handler = (id, request, token) => old.Task;
        var refresh = vm.RefreshPacSlotAsync(slot, forceRefresh: true);
        await vm.CloseAnalysisAsync();
        old.SetResult(FakePacAlgorithmClient.Response("stale", new PacAnalyzeRequest()));
        await refresh;
        Assert.False(vm.PacAnalysis.HasData);
        Assert.False(vm.IsPacAnalysisPanelOpen);
    }

    [Fact]
    public async Task RecordingReviewViewModel_OpensPacPanelAndCloses()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["O1"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("O1-REF", "O1-REF", "O1", "V", true, null)], profile.Id);
        var client = new FakePacAlgorithmClient();
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "pac.edf", ".edf", "sha", 200.0, 60.0, ["O1"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 60);
        await using var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/pac-fixture",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.SeekAsync(30);

        await vm.OpenAnalysisAsync(RecordingReviewViewModel.PacPanelId);
        Assert.True(vm.IsPacAnalysisPanelOpen);
        Assert.True(vm.IsPacSlotOpen);
        Assert.Equal(1, client.Calls);
        Assert.True(vm.PacAnalysis.HasData);

        await vm.CloseAnalysisAsync();
        Assert.False(vm.IsPacAnalysisPanelOpen);
    }

    [Fact]
    public async Task PacMontageRefresh_PreservesSelectedChannelInSingleChannelRequest()
    {
        var client = new FakePacAlgorithmClient();
        await using var vm = await CreatePacReviewAsync(client);
        vm.PacAnalysis.SelectedChannel = "O1-REF";

        await vm.OpenAnalysisAsync(RecordingReviewViewModel.PacPanelId);

        Assert.Equal(["O1-REF"], client.Requests.Single().Channels);
        Assert.Equal("O1-REF", vm.PacAnalysis.SelectedChannel);
    }
}
