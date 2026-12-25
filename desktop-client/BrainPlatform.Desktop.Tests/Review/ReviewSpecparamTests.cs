using System.Text.Json;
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
        public List<SpecparamAnalyzeRequest> Requests { get; } = [];
        public TaskCompletionSource FirstRequestStarted { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public TaskCompletionSource ReleaseFirstRequest { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public TaskCompletionSource SecondRequestStarted { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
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

        public async Task<SpecparamAnalyzeResponse> ComputeSpecparamAsync(
            string recordingId,
            SpecparamAnalyzeRequest request,
            CancellationToken cancellationToken = default)
        {
            Calls++;
            LastRequest = request;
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
            return BuildSampleSpecparamResponse(recordingId, request);
        }
    }

    internal static SpecparamAnalyzeResponse BuildSampleSpecparamResponse(
        string recordingId,
        SpecparamAnalyzeRequest request)
    {
        double[] freqs = [2.0, 6.0, 10.0, 14.0, 20.0];
        var peakAlpha = new SpecparamPeakDto("Alpha", "#F59E0B", 10.0, 0.65, 2.4, 1.2, [0.0, 0.05, 0.65, 0.05, 0.0], 5.8, 0.90, 0.15, 5, 0.85, "reliable");
        var peakBeta = new SpecparamPeakDto("Beta", "#EF4444", 20.0, 0.30, 3.0, 1.5, [0.0, 0.0, 0.01, 0.05, 0.30], 4.2, 0.80, 0.25, 5, 0.72, "reliable");
        var chO1 = new SpecparamChannelResultDto(
            "O1", true, null, 1.2, 1.35, 18.0, 0.96, 0.03,
            [0.8, 0.2, 0.55, -0.3, -0.2],
            [0.8, 0.2, 0.55, -0.3, -0.2],
            [0.8, 0.15, -0.1, -0.35, -0.5],
            [0.0, 0.05, 0.65, 0.05, 0.30],
            [peakAlpha, peakBeta],
            KneeFreqHz: 8.51,
            ExponentCiLow: 1.25,
            ExponentCiHigh: 1.45,
            QualityStatus: "valid",
            SignalQuality: "valid",
            AperiodicQuality: "valid",
            PeriodicQuality: "valid",
            ModelQuality: "valid",
            ReliablePeakCount: 2,
            ValidSubwindowCount: 5);
        var chF3 = new SpecparamChannelResultDto(
            "F3", true, null, 1.0, 1.15, null, 0.94, 0.04,
            [0.7, 0.15, 0.25, -0.2, -0.15],
            [0.7, 0.15, 0.25, -0.2, -0.15],
            [0.7, 0.12, -0.05, -0.25, -0.4],
            [0.0, 0.03, 0.30, 0.05, 0.25],
            [peakAlpha],
            QualityStatus: "valid",
            SignalQuality: "valid",
            AperiodicQuality: "valid",
            PeriodicQuality: "valid",
            ModelQuality: "valid",
            ReliablePeakCount: 1,
            ValidSubwindowCount: 5);
        var grid = Enumerable.Range(0, 5)
            .Select(_ => (IReadOnlyList<double?>)[1.15, 1.20, 1.25, 1.30, 1.35])
            .ToArray();
        var topo = new SpecparamTopomapDto(
            true, 1.15, 1.35, 1.25,
            [new("O1", -0.3, 0.8, 1.35), new("F3", -0.4, -0.4, 1.15), new("O2", 0.3, 0.8, 1.25)],
            5, 5, grid, UnavailableReason: null, SpatialCoverageRatio: 0.42);

        return new SpecparamAnalyzeResponse(
            recordingId, request.StartSeconds, request.WindowSeconds, request.StartSeconds,
            request.StartSeconds + request.WindowSeconds, 200.0, request.FreqMinHz, request.FreqMaxHz,
            request.AperiodicMode, 10, 10, 4.0, freqs, ["O1", "F3"], ["A1"], [chO1, chF3], topo, [],
            "specparam-decompose-v3.1", EffectiveDurationSeconds: request.WindowSeconds);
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
        Assert.Equal(8, vm.MetricRows.Count);
        Assert.Contains(vm.MetricRows, m => m.Name == "非周期指数 (Exponent)" && m.Value == "1.350");
        Assert.Contains(vm.MetricRows, m => m.Name == "指数 95% CI" && m.Value == "1.250 – 1.450");
        Assert.Contains(vm.MetricRows, m => m.Name.StartsWith("四层质量") && m.HasToolTip && m.ToolTip!.Contains("候选峰复现率"));
        Assert.Contains(vm.MetricRows, m => m.Name.Contains("拐点频率") && m.Value == "8.51 Hz");

        vm.SelectedChannel = "F3";
        Assert.Single(vm.PeakRows);
        Assert.Equal("F3", vm.ActiveChannelResult?.Channel);

        var csv = vm.BuildCsvContent();
        Assert.NotNull(csv);
        Assert.Contains("Channel,Success,Offset,Exponent,ExponentCILow,ExponentCIHigh,Knee,KneeFreqHz,RSquared,MAE,SignalQuality,AperiodicQuality,PeriodicQuality,ModelQuality,QualityStatus,ReliablePeakCount,TransientPeakCount,PeakCount,AlgorithmVersion,PeaksSummary", csv);
        Assert.Contains("O1,true", csv);
        Assert.Equal("可信", vm.PeakRows[0].ReliabilityText);
    }

    [Fact]
    public void SpecparamViewModel_PreservesUnavailableSelectedChannelInsteadOfShowingAnotherChannel()
    {
        var vm = new SpecparamReviewAnalysisViewModel { SelectedChannel = "C4" };
        var response = BuildSampleSpecparamResponse("rec-1", new SpecparamAnalyzeRequest());

        vm.ApplyResponse(response);

        Assert.Equal("C4", vm.SelectedChannel);
        Assert.Contains("C4", vm.AvailableChannels);
        Assert.Null(vm.ActiveChannelResult);
        Assert.False(vm.HasData);
        Assert.Contains("C4", vm.StatusText);
        Assert.Contains("不在本次 FOOOF 结果", vm.StatusText);
    }

    [Fact]
    public void SpecparamCsv_AndQualityReasons_PreserveEvidenceWithDecimalComma()
    {
        var previous = System.Globalization.CultureInfo.CurrentCulture;
        try
        {
            System.Globalization.CultureInfo.CurrentCulture = new System.Globalization.CultureInfo("de-DE");
            var vm = new SpecparamReviewAnalysisViewModel();
            var sample = BuildSampleSpecparamResponse("rec-1", new SpecparamAnalyzeRequest());
            var ch = sample.Channels[0] with { AperiodicQuality = "low_confidence", QualityFlags = ["wide_exponent_ci"] };
            vm.ApplyResponse(sample with { Channels = [ch], RequestedFreqMinHz = 2.11, EffectiveFreqMinHz = 2.25 });
            Assert.Contains(vm.MetricRows, row => row.Name == "指数 95% CI" && row.Value == "1,250 – 1,450");
            Assert.Contains(vm.MetricRows, row => row.Value.Contains("指数区间过宽"));
            Assert.Equal("可信", vm.PeakRows[0].ReliabilityText);
            Assert.Contains("通过质量检查", vm.PeakRows[0].ReliabilityToolTip);
            Assert.Contains("稳定性=0,85", vm.PeakRows[0].ReliabilityToolTip);
            var csv = vm.BuildCsvContent()!;
            Assert.Contains("O1,true,1.200000,1.350000,1.250000,1.450000", csv);
            Assert.Contains("Alpha:10.00Hz(PW=0.650", csv);
            Assert.Contains(",2.110000,,2.250000,", csv);
            Assert.Contains(",5,wide_exponent_ci,0.420000,", csv);
            vm.ApplyResponse(sample with { Channels = [ch with { Success = false, QualityFlags = ["flat_or_zero_spectrum"] }] });
            Assert.Empty(vm.PeakRows);
            Assert.Contains(vm.MetricRows, row => row.Value.Contains("平直或零功率谱"));
        }
        finally { System.Globalization.CultureInfo.CurrentCulture = previous; }
    }

    [Fact]
    public void LegacySpecparamJson_WithoutQualityFields_DefaultsToUnknownNeverReliable()
    {
        const string legacyJson = """
            {
              "band": "Alpha",
              "color_hex": "#F59E0B",
              "center_freq_hz": 10.0,
              "power_log10": 0.5,
              "bandwidth_hz": 2.0,
              "sigma_hz": 1.0,
              "curve_log10": [0.0, 0.5]
            }
            """;
        var dto = JsonSerializer.Deserialize<SpecparamPeakDto>(legacyJson)!;
        Assert.Equal("unknown", dto.QualityStatus);

        const string legacyChJson = """
            {
              "channel": "O1",
              "success": true,
              "offset": 1.0,
              "exponent": 1.3,
              "r_squared": 0.95,
              "mae": 0.05,
              "original_log10": [0.5],
              "modeled_log10": [0.5],
              "aperiodic_log10": [0.5],
              "flattened_log10": [0.0],
              "peaks": []
            }
            """;
        var chDto = JsonSerializer.Deserialize<SpecparamChannelResultDto>(legacyChJson)!;
        Assert.Equal("unknown", chDto.QualityStatus);
        Assert.Equal("unknown", chDto.SignalQuality);
        Assert.Equal("unknown", chDto.AperiodicQuality);
        Assert.Equal("unknown", chDto.PeriodicQuality);
        Assert.Equal("unknown", chDto.ModelQuality);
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
        Assert.False(vm.SpecparamAnalysis.FollowCursor);
        Assert.Equal(1, client.Calls);
        Assert.Equal("fixed", client.LastRequest?.AperiodicMode);
        Assert.Equal(2.0, client.LastRequest?.FreqMinHz);
        Assert.True(vm.SpecparamAnalysis.HasData);

        var slot = vm.GetOpenSlot(RecordingReviewViewModel.SpecparamPanelId)!;
        // Seeking with FollowCursor=false does not recompute and marks result expired
        await vm.SeekAsync(45);
        await Task.Delay(80);
        Assert.Equal(1, client.Calls);
        Assert.True(slot.IsCursorResultExpired);

        // Enabling FollowCursor=true recomputes immediately and follows subsequent seeks
        vm.SpecparamAnalysis.FollowCursor = true;
        await Task.Delay(80);
        Assert.Equal(2, client.Calls);
        Assert.False(slot.IsCursorResultExpired);

        await vm.SeekAsync(70);
        await Task.Delay(80);
        Assert.Equal(3, client.Calls);

        // Disabling FollowCursor locks current view across seeks
        vm.SpecparamAnalysis.FollowCursor = false;
        await vm.SeekAsync(25);
        await Task.Delay(80);
        Assert.Equal(3, client.Calls);

        // Manual run still works while locked
        vm.RunSpecparamAnalysisCommand.Execute(null);
        await Task.Delay(80);
        Assert.Equal(4, client.Calls);

        await vm.CloseAnalysisAsync(RecordingReviewViewModel.SpecparamPanelId);
        Assert.False(vm.IsSpecparamSlotOpen);
    }

    [Fact]
    public async Task SpecparamParameterChangeWithFollowCursorOff_RunsLatestRequestAfterCancellation()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["F3"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("F3-REF", "F3-REF", "F3", "V", true, null)], profile.Id);
        var client = new FakeSpecparamAlgorithmClient { HoldFirstRequest = true };
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "sp-pending.edf", ".edf", "sha", 200.0, 100.0, ["F3"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 100);
        await using var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/specparam-pending-fixture",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.SeekAsync(15);

        var opening = vm.OpenAnalysisAsync(RecordingReviewViewModel.SpecparamPanelId);
        await client.FirstRequestStarted.Task.WaitAsync(TimeSpan.FromSeconds(5));
        vm.SpecparamAnalysis.FollowCursor = false;
        vm.SpecparamAnalysis.SelectedWindowSeconds = 60;
        client.ReleaseFirstRequest.TrySetResult();
        await opening;
        await client.SecondRequestStarted.Task.WaitAsync(TimeSpan.FromSeconds(5));

        Assert.Equal(2, client.Calls);
        Assert.Equal(60, client.Requests[1].WindowSeconds);
    }

    [Fact]
    public void SpecparamReviewAnalysisPanel_LoadsAndFitsHoverTextInNarrowPlots()
    {
        Exception? failure = null;
        var thread = new Thread(() =>
        {
            try
            {
                var panel = new SpecparamReviewAnalysisPanel();
                Assert.NotNull(panel);
                var text = new System.Windows.Media.FormattedText(
                    "12.0 Hz · 观测 -10.15 · 1/f -10.34 · 周期残差 +0.19",
                    System.Globalization.CultureInfo.InvariantCulture, System.Windows.FlowDirection.LeftToRight,
                    new System.Windows.Media.Typeface("Segoe UI"), 10, System.Windows.Media.Brushes.Black, 1.5);
                var plot = new System.Windows.Rect(52, 22, 140, 110);
                Assert.True(text.Width > plot.Width);
                var box = BrainPlatform.Desktop.Modules.Review.Views.Specparam.SpecparamDecompositionChartControl
                    .LayoutHoverLabel(plot, plot.Right, text);
                Assert.False(box.IsEmpty);
                Assert.True(plot.Contains(box));
                plot.Height = 15;
                Assert.True(BrainPlatform.Desktop.Modules.Review.Views.Specparam.SpecparamDecompositionChartControl
                    .LayoutHoverLabel(plot, plot.Left, text).IsEmpty);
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
