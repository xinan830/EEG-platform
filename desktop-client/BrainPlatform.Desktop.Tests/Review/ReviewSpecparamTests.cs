using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using BrainPlatform.Desktop.Modules.Review.Views;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    private sealed class FakeSpecparamAlgorithmClient : IAlgorithmClient, ISpecparamClient
    {
        public int Calls { get; private set; }
        public SpecparamAnalyzeRequest? LastRequest { get; private set; }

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

        public Task<SpecparamAnalyzeResponse> ComputeSpecparamAsync(
            string recordingId,
            SpecparamAnalyzeRequest request,
            CancellationToken cancellationToken = default)
        {
            Calls++;
            LastRequest = request;
            return Task.FromResult(BuildSampleSpecparamResponse(recordingId, request));
        }
    }

    internal static SpecparamAnalyzeResponse BuildSampleSpecparamResponse(
        string recordingId,
        SpecparamAnalyzeRequest request)
    {
        double[] freqs = [2.0, 6.0, 10.0, 14.0, 20.0];
        var peakAlpha = new SpecparamPeakDto("Alpha", "#F59E0B", 10.0, 0.65, 2.4, 1.2, [0.0, 0.05, 0.65, 0.05, 0.0]);
        var peakBeta = new SpecparamPeakDto("Beta", "#EF4444", 20.0, 0.30, 3.0, 1.5, [0.0, 0.0, 0.01, 0.05, 0.30]);
        var chO1 = new SpecparamChannelResultDto(
            "O1", true, null, 1.2, 1.35, 18.0, 0.96, 0.03,
            [0.8, 0.2, 0.55, -0.3, -0.2],
            [0.8, 0.2, 0.55, -0.3, -0.2],
            [0.8, 0.15, -0.1, -0.35, -0.5],
            [0.0, 0.05, 0.65, 0.05, 0.30],
            [peakAlpha, peakBeta],
            KneeFreqHz: 8.51);
        var chF3 = new SpecparamChannelResultDto(
            "F3", true, null, 1.0, 1.15, null, 0.94, 0.04,
            [0.7, 0.15, 0.25, -0.2, -0.15],
            [0.7, 0.15, 0.25, -0.2, -0.15],
            [0.7, 0.12, -0.05, -0.25, -0.4],
            [0.0, 0.03, 0.30, 0.05, 0.25],
            [peakAlpha]);
        var grid = Enumerable.Range(0, 5)
            .Select(_ => (IReadOnlyList<double?>)[1.15, 1.20, 1.25, 1.30, 1.35])
            .ToArray();
        var topo = new SpecparamTopomapDto(
            true, 1.15, 1.35, 1.25,
            [new("O1", -0.3, 0.8, 1.35), new("F3", -0.4, -0.4, 1.15), new("O2", 0.3, 0.8, 1.25)],
            5, 5, grid);

        return new SpecparamAnalyzeResponse(
            recordingId, request.StartSeconds, request.WindowSeconds, request.StartSeconds,
            request.StartSeconds + request.WindowSeconds, 200.0, request.FreqMinHz, request.FreqMaxHz,
            request.AperiodicMode, 10, 10, 4.0, freqs, ["O1", "F3"], ["A1"], [chO1, chF3], topo, [],
            "specparam-decompose-v1");
    }

    [Fact]
    public void SpecparamViewModel_SwitchesChannelsAndExportsCsv()
    {
        var vm = new SpecparamReviewAnalysisViewModel();
        var resp = BuildSampleSpecparamResponse("rec-1", new SpecparamAnalyzeRequest());
        vm.ApplyResponse(resp);

        Assert.True(vm.HasData);
        Assert.Equal("O1", vm.SelectedChannel);
        Assert.Equal(2, vm.PeakRows.Count);
        Assert.Equal(6, vm.MetricRows.Count);
        Assert.Contains(vm.MetricRows, m => m.Name.Contains("非周期指数"));
        Assert.Contains(vm.MetricRows, m => m.Name.Contains("拐点频率") && m.Value == "8.51 Hz");

        vm.SelectedChannel = "F3";
        Assert.Single(vm.PeakRows);
        Assert.Equal("F3", vm.ActiveChannelResult?.Channel);

        var csv = vm.BuildCsvContent();
        Assert.NotNull(csv);
        Assert.Contains("Channel,Success,Offset,Exponent,Knee,KneeFreqHz,RSquared,MAE,SignalQuality,AperiodicQuality,QualityStatus,ReliablePeakCount,PeakCount,PeaksSummary", csv);
        Assert.Contains("O1,true", csv);
        Assert.Contains("可信", vm.PeakRows[0].ReliabilityText);
    }

    [Fact]
    public async Task RecordingReviewViewModel_OpensSpecparamPanelAndCloses()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["F3"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("F3-REF", "F3-REF", "F3", "V", true, null)], profile.Id);
        var client = new FakeSpecparamAlgorithmClient();
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "sp.edf", ".edf", "sha", 200.0, 100.0, ["O1", "F3"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 100);
        await using var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/specparam-fixture",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.SeekAsync(15);

        await vm.OpenAnalysisAsync(RecordingReviewViewModel.SpecparamPanelId);

        Assert.True(vm.IsSpecparamAnalysisPanelOpen);
        Assert.True(vm.IsSpecparamSlotOpen);
        Assert.True(vm.SpecparamAnalysis.FollowCursor);
        Assert.Equal(1, client.Calls);
        Assert.Equal("fixed", client.LastRequest?.AperiodicMode);
        Assert.Equal(2.0, client.LastRequest?.FreqMinHz);
        Assert.True(vm.SpecparamAnalysis.HasData);

        // Seeking with FollowCursor=true automatically triggers refresh
        await vm.SeekAsync(45);
        await Task.Delay(80);
        Assert.Equal(2, client.Calls);

        // Disabling FollowCursor locks current view across seeks
        vm.SpecparamAnalysis.FollowCursor = false;
        await vm.SeekAsync(70);
        await Task.Delay(80);
        Assert.Equal(2, client.Calls);

        // Manual run still works while locked
        vm.RunSpecparamAnalysisCommand.Execute(null);
        await Task.Delay(80);
        Assert.Equal(3, client.Calls);

        await vm.CloseAnalysisAsync(RecordingReviewViewModel.SpecparamPanelId);
        Assert.False(vm.IsSpecparamSlotOpen);
    }

    [Fact]
    public void SpecparamReviewAnalysisPanel_InstantiatesWithoutMissingResources()
    {
        Exception? failure = null;
        var thread = new Thread(() =>
        {
            try
            {
                var panel = new SpecparamReviewAnalysisPanel();
                Assert.NotNull(panel);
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
}
