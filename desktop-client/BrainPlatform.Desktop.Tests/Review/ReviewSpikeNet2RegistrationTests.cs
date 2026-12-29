using System.Net;
using System.Net.Http;
using System.Net.Http.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public async Task SpikeNet2_first_panel_registers_local_recording_and_checks_range_before_manual_scan(bool failFirst)
    {
        var handler = new SpikeNet2RegistrationHandler(failFirst);
        using var http = new HttpClient(handler) { BaseAddress = new Uri("http://localhost/") };
        var client = new HttpAlgorithmClient(http);
        var reader = new FakeReader(Manifest(Configuration()), 1.5);
        var catalog = new RecordingMontageCatalogResult(null, AcquisitionMontageStatus.MissingSnapshot,
            new RawSignalViewDefinition(["F3"]), [], []);
        await using var vm = new RecordingReviewViewModel(reader, catalog, recordingDirectory: "_temp/ied",
            analysisCoordinators: [new ReviewAnalysisCoordinator(new ReviewWindowAnalysisAdapter(client, "rbp", "RBP"))],
            algorithmClient: client);
        await vm.InitializeAsync();
        await vm.OpenAnalysisAsync(RecordingReviewViewModel.SpikeNet2IedPanelId);
        var panel = vm.SpikeNet2Analysis;
        if (failFirst)
        {
            Assert.Contains("刷新", panel.RunStatusText);
            await panel.RefreshCurrentStateAsync();
        }
        Assert.Equal(failFirst ? 2 : 1, handler.Registrations);
        Assert.Contains("按共同参考假设处理", panel.EligibilityStatusText);
        Assert.True(panel.CanStartScan);
        Assert.Empty(panel.EligibilityIssues);
        foreach (var (start, end) in new[] { ("21", "12"), ("0", "2"), ("0.01", "1.01"), ("0", "0.5") })
        {
            panel.ScanStartSecondsText = start;
            panel.ScanEndSecondsText = end;
            Assert.True(panel.HasError);
            Assert.False(panel.CanStartScan);
            await panel.StartScanAsync();
        }
        Assert.Null(handler.Scan);
        panel.SetFullRangeCommand.Execute(null);
        Assert.Equal("0", panel.ScanStartSecondsText);
        Assert.Equal("1.5", panel.ScanEndSecondsText);
        Assert.True(panel.CanStartScan);
        panel.ScanStartSecondsText = "0.25";
        panel.ScanEndSecondsText = "1.25";
        Assert.True(panel.CanStartScan);
        Assert.False(panel.HasError);
        await panel.StartScanAsync();
        Assert.Equal(new SpikeNet2CreateRunRequest(0.25, 1.25, SplitPeaks: true, AssumeSharedReference: true), handler.Scan);
        Assert.True(panel.IsScanning, panel.ErrorMessage);
    }

    private sealed class SpikeNet2RegistrationHandler(bool failFirst) : HttpMessageHandler
    {
        public int Registrations { get; private set; }
        public SpikeNet2CreateRunRequest? Scan { get; private set; }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            switch (request.RequestUri!.AbsolutePath)
            {
                case "/api/recordings/register-wpf":
                    if (++Registrations == 1 && failFirst) throw new HttpRequestException("offline");
                    return Ok(new RegisteredRecording("local", "fixture", ".wpf", "now", 128, 1.5, ["F3"], "sha"));
                case "/api/recordings/local/ied/eligibility":
                    return Ok(new SpikeNet2EligibilityResponse("local", false, "v1", 128, 128, 32, 128, 1.5,
                        ["F3"], ["F3"], new Dictionary<string, string>(), [],
                        [new("SPIKENET2_CONFIRM_REFERENCE", "核实参考", [])],
                        new(true, "ready", "", "v1", null, "1", null, null, null, null, true, false, true)));
                case "/api/recordings/local/ied/runs" when request.Method == HttpMethod.Get:
                    return Ok(Array.Empty<SpikeNet2RunResponse>());
                case "/api/recordings/local/ied/runs" when request.Method == HttpMethod.Post:
                    Scan = await request.Content!.ReadFromJsonAsync<SpikeNet2CreateRunRequest>(ct);
                    return Ok(new { status = "queued", recording_id = "local", run_id = "run", excluded_reasons = new { } });
                default:
                    throw new InvalidOperationException(request.RequestUri.AbsolutePath);
            }
        }

        private static HttpResponseMessage Ok(object body) => new(HttpStatusCode.OK) { Content = JsonContent.Create(body) };
    }
}
