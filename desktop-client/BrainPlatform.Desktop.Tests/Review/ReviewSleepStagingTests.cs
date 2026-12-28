using System.Collections;
using System.Net;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Windows;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Channels.Api;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Preprocessing;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using BrainPlatform.Desktop.Modules.Review.Views;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class ReviewSleepStagingTests
{
    internal static SleepStagingOptionsResponse CreateOptions(bool eligible = true) => new(
        RecordingId: "rec-sleep-1",
        MontageId: null,
        DurationSeconds: 305.0,
        SamplingRateHz: 100.0,
        EpochCount: 10,
        EpochDurationSeconds: 30.0,
        TrailingUnscoredSeconds: 5.0,
        IsEligible: eligible,
        BlockingCode: eligible ? null : "SLEEP_STAGING_RECORDING_TOO_SHORT",
        BlockingMessage: eligible ? null : "睡眠分期至少需要 300 秒。",
        EegChannels: new[]
        {
            new SleepStagingChannelCandidateDto("C4", "eeg", null, false, "native:1", "acquisition_snapshot"),
            new SleepStagingChannelCandidateDto("Fp1", "eeg", null, true, "native:0", "acquisition_snapshot"),
        },
        EogChannels: new[]
        {
            new SleepStagingChannelCandidateDto("Fp1", "eeg", null, true, "native:0", "acquisition_snapshot"),
        },
        EmgChannels: Array.Empty<SleepStagingChannelCandidateDto>(),
        RecommendedEegChannel: "C4",
        RecommendedEogSourceKey: "native:0",
        RecommendedEmgSourceKey: null,
        PredictedModalityMode: "eeg_eog_proxy",
        Warnings: new[] { "当前未接入下颌 EMG，REM 与 N1/清醒期边界置信度可能偏低。" });

    internal static SleepStagingResponse CreateResponse(bool allWake = false)
    {
        var stages = new[] { "W", "N1", "N2", "N3", "R", "N2", "N2", "R", "N1", "W" };
        if (allWake) stages = Enumerable.Repeat("W", 10).ToArray();
        var epochs = stages.Select((s, i) => new SleepStagingEpochDto(
            EpochIndex: i,
            StartSeconds: i * 30.0,
            EndSeconds: (i + 1) * 30.0,
            Stage: s,
            Confidence: 0.85,
            Probabilities: new Dictionary<string, double>
            {
                ["W"] = s == "W" ? 0.85 : 0.03,
                ["N1"] = s == "N1" ? 0.85 : 0.04,
                ["N2"] = s == "N2" ? 0.85 : 0.04,
                ["N3"] = s == "N3" ? 0.85 : 0.04,
                ["R"] = s == "R" ? 0.85 : 0.05,
            })).ToArray();
        return new SleepStagingResponse(
            RecordingId: "rec-sleep-1",
            Epochs: epochs,
            Statistics: new SleepStagingStatisticsDto(
                EpochCount: 10,
                EpochDurationSeconds: 30.0,
                TibMinutes: 5.0,
                SptMinutes: allWake ? 0.0 : 4.0,
                TstMinutes: allWake ? 0.0 : 4.0,
                WasoMinutes: allWake ? null : 0.0,
                SleepEfficiencyPct: allWake ? 0.0 : 80.0,
                SleepMaintenanceEfficiencyPct: allWake ? null : 100.0,
                SleepOnsetLatencyMinutes: allWake ? null : 0.5,
                RemLatencyMinutes: allWake ? null : 2.0,
                StageDurationsMinutes: new Dictionary<string, double> { ["W"] = allWake ? 5.0 : 1.0, ["N1"] = 1.0, ["N2"] = 1.5, ["N3"] = 0.5, ["R"] = 1.0 },
                StagePercentages: new Dictionary<string, double> { ["W"] = allWake ? 100.0 : 20.0, ["N1"] = 25.0, ["N2"] = 37.5, ["N3"] = 12.5, ["R"] = 25.0 }),
            Provenance: new SleepStagingProvenanceDto(
                AlgorithmVersion: "sleep-staging-yasa-v1",
                EngineName: "yasa",
                EngineVersion: "0.7.0",
                LightGbmVersion: "4.7.0",
                ClassifierModelId: "clf_eeg+eog_lgb_0.5.0.joblib",
                ClassifierSha256: "abc123",
                ModalityMode: "eeg_eog_proxy",
                EegChannel: "C4",
                EegSourceKey: "native:1",
                EogChannel: "Fp1",
                EogSourceKey: "native:0",
                EogChannelRole: "eog_proxy",
                EmgChannel: null,
                EmgSourceKey: null,
                MontageId: null,
                AnalysisReference: "original_recording_no_software_rereference",
                SourceSha256: "sha-1",
                SignalViewSha256: null,
                RoleFingerprint: "rfp-1",
                SamplingRateHz: 100.0,
                SignalUnit: "V",
                EpochCount: 10,
                TrailingUnscoredSeconds: 5.0,
                PreprocessingNote: "原始宽带物理 V",
                Warnings: new[] { "当前未接入下颌 EMG。" }));
    }

    [Fact]
    public async Task HttpClientDeserializesOptionsAndNullableStatistics()
    {
        var resp = CreateResponse(allWake: true);
        var json = JsonSerializer.Serialize(resp);
        using var handler = new StubHandler(_ => Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK)
        {
            Content = new StringContent(json, Encoding.UTF8, "application/json"),
        }));
        using var http = new HttpClient(handler) { BaseAddress = new Uri("http://127.0.0.1:8000/") };
        var client = new HttpAlgorithmClient(http);

        var parsed = await client.ComputeSleepStagingAsync("rec-sleep-1", new SleepStagingRequest());
        Assert.Equal(10, parsed.Epochs.Count);
        Assert.Null(parsed.Statistics.WasoMinutes);
        Assert.Null(parsed.Statistics.SleepOnsetLatencyMinutes);
        Assert.Equal("clf_eeg+eog_lgb_0.5.0.joblib", parsed.Provenance.ClassifierModelId);
    }

    [Fact]
    public void ReviewRetainsOriginalStageAndNonzeroSparseDensity()
    {
        var source = CreateResponse();
        var epochs = source.Epochs.ToArray();
        epochs[2] = epochs[2] with { OriginalStage = "N2", Stage = "R", QualityFlags = ["局部恒值"] };
        var reviewed = source with { Epochs = epochs, Review = new(new string('a', 64), 1, 9, new() { [2] = "R" }) };
        var result = JsonSerializer.Deserialize<SleepStagingResponse>(JsonSerializer.Serialize(reviewed))!;
        Assert.Equal("R", result.Review!.Corrections[2]);
        var vm = new SleepStagingReviewAnalysisViewModel();
        vm.ApplyResponse(result, 65);
        Assert.Contains("人工 R · AI N2", vm.CurrentEpochBadgeText);
        Assert.Contains("局部恒值", vm.CurrentEpochTimeText);
        var sparse = new SleepMicrostructureSummaryDto("spindle", "N3", 2, 89, 2d / 89, null, null);
        Assert.Contains("022", sparse.DensityText);
        Assert.Equal("无有效时长", (sparse with { DensityPerMinute = null }).DensityText);
    }

    [Fact]
    public void ViewModelOptionsBackComboBoxSafelyAndSyncCursor()
    {
        var vm = new SleepStagingReviewAnalysisViewModel();
        vm.ApplyOptions(CreateOptions());

        // Guard against Roslyn C# 12 single-element collection expression IList.IndexOf InvalidCastException
        Assert.Equal(-1, ((IList)vm.EegOptions).IndexOf("nonexistent-string"));
        Assert.Equal(-1, ((IList)vm.EogOptions).IndexOf("nonexistent-string"));
        Assert.Equal(-1, ((IList)vm.EmgOptions).IndexOf("nonexistent-string"));

        vm.ApplyResponse(CreateResponse(), 65.0);
        Assert.True(vm.HasResult);
        Assert.NotNull(vm.CurrentEpoch);
        Assert.Equal(2, vm.CurrentEpoch!.EpochIndex);
        Assert.Equal("N2", vm.CurrentEpoch.Stage);
        Assert.Equal("#3 · 00:01:00 – 00:01:30", vm.CurrentEpochTimeText);
        Assert.Equal(5, vm.StageCompositionSegments.Count);
        Assert.Equal(1.0, vm.StageCompositionSegments.Sum(s => s.Fraction), 3);

        // Trailing unscored remainder > 300s has no active epoch
        vm.SetCursorSeconds(302.0);
        Assert.Null(vm.CurrentEpoch);
        Assert.Contains("末尾未评分", vm.CurrentEpochHeaderText);

        vm.Clear("录音太短");
        Assert.False(vm.HasResult);
        Assert.Empty(vm.Epochs);
        Assert.Equal("--", vm.TibText);
    }

    [Fact]
    public void SleepStagingPanelAndHypnogramRenderInRealStaWindowWithoutExceptions()
    {
        Exception? failure = null;
        var thread = new Thread(() =>
        {
            try
            {
                var vm = new SleepStagingReviewAnalysisViewModel();
                vm.ApplyOptions(CreateOptions());
                vm.ApplyResponse(CreateResponse(), 45.0);

                var panel = new SleepStagingReviewAnalysisPanel
                {
                    DataContext = new { CardHeaderTitle = "睡眠分期", SleepStagingAnalysis = vm, AnalysisPreparationText = string.Empty },
                };
                var window = new Window
                {
                    Width = 520,
                    Height = 680,
                    ShowInTaskbar = false,
                    WindowStyle = WindowStyle.None,
                    Left = -10000,
                    Top = -10000,
                    Content = panel,
                };
                window.Show();
                window.UpdateLayout();
                vm.IsChannelSettingsOpen = true;
                vm.IsReviewDrawerOpen = true;
                vm.IsDetailsExpanded = true;
                vm.SetCursorSeconds(125.0);
                window.UpdateLayout();

                // Verify microstructure filter chips and overnight 940-epoch hypnogram rendering
                vm.ApplyMicrostructure(new SleepMicrostructureResponse(
                    StagingDigest: "d", Channel: "C4", SamplingRateHz: 100, ScoredDurationSeconds: 300,
                    EngineVersion: "0.7.0",
                    Isolated: false, Events:
                    [
                        new("spindle", "N2", "C4", 10, 10.5, 11, 1.0, 42, 13.0, null, null),
                        new("slow_wave", "N3", "C4", 20, 20.4, 21, 1.0, 95, 1.2, -55, 220),
                    ],
                    Summaries:
                    [
                        new("spindle", "N2", 1, 1.0, 1.0, 1.0, 42),
                        new("slow_wave", "N3", 1, 1.0, 1.0, 1.0, 95),
                    ]));
                Assert.Equal(2, vm.FilteredMicrostructureEvents.Count);
                vm.IsFilterSpindle = true;
                Assert.Single(vm.FilteredMicrostructureEvents);
                vm.IsFilterSlowWave = true;
                Assert.Single(vm.FilteredMicrostructureEvents);
                Assert.Equal("slow_wave", vm.FilteredMicrostructureEvents[0].Kind);
                vm.IsFilterAll = true;
                Assert.Equal(2, vm.FilteredMicrostructureEvents.Count);

                var longEpochs = Enumerable.Range(0, 940).Select(i => new SleepStagingEpochDto(
                    i, i * 30.0, (i + 1) * 30.0,
                    i % 120 < 20 ? "R" : (i % 60 < 15 ? "N3" : "N2"),
                    0.9, new Dictionary<string, double> { ["W"] = 0.02, ["R"] = 0.1, ["N1"] = 0.03, ["N2"] = 0.8, ["N3"] = 0.05 })).ToArray();
                vm.ApplyResponse(CreateResponse() with { Epochs = longEpochs }, 3600.0);
                window.UpdateLayout();

                // Verify overview/zoom presets and HH:mm:ss range formatting
                var chart = panel.HypnogramChart;
                chart.SetZoomMinutes(30);
                window.UpdateLayout();
                Assert.True(chart.IsZoomed);
                Assert.Equal(30, chart.ActiveZoomMinutes);
                Assert.Matches(@"^\d{2}:\d{2}:\d{2} – \d{2}:\d{2}:\d{2}$", chart.ViewRangeText);
                chart.SetZoomMinutes(5);
                window.UpdateLayout();
                Assert.Equal(5, chart.ActiveZoomMinutes);
                Assert.Equal("00:57:30 – 01:02:30", chart.ViewRangeText);
                vm.ApplyResponse(CreateResponse() with { Epochs = longEpochs.ToArray() }, 3600.0);
                window.UpdateLayout();
                Assert.Equal("00:57:30 – 01:02:30", chart.ViewRangeText);
                vm.SetCursorSeconds(0);
                chart.SetZoomMinutes(10);
                Assert.Equal("00:00:00 – 00:10:00", chart.ViewRangeText);
                vm.SetCursorSeconds(28199);
                chart.SetZoomMinutes(60);
                Assert.Equal("06:50:00 – 07:50:00", chart.ViewRangeText);
                chart.SetOverview();
                window.UpdateLayout();
                Assert.False(chart.IsZoomed);
                window.Close();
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

    internal sealed class StubHandler(Func<HttpRequestMessage, Task<HttpResponseMessage>> responder) : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken) =>
            responder(request);
    }
}

public sealed partial class RecordingReviewViewModelTests
{
    [Fact]
    public async Task SleepStagingIgnoresIcaReferenceConflictAndClearsResultWhenChannelsChange()
    {
        var next = new TaskCompletionSource<HttpResponseMessage>(TaskCreationOptions.RunContinuationsAsynchronously);
        var nextRequest = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var applied = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var posts = 0;
        using var handler = new ReviewSleepStagingTests.StubHandler(request =>
        {
            if (request.Method == HttpMethod.Get)
                return Task.FromResult(JsonResponse(ReviewSleepStagingTests.CreateOptions()));
            if (++posts == 1)
                return Task.FromResult(JsonResponse(ReviewSleepStagingTests.CreateResponse()));
            nextRequest.TrySetResult();
            return next.Task;
        });
        using var http = new HttpClient(handler) { BaseAddress = new Uri("http://127.0.0.1:8000/") };
        var configuration = Configuration();
        var catalog = new RecordingMontageCatalogResult(null, AcquisitionMontageStatus.MissingSnapshot,
            new RawSignalViewDefinition(["F3"]), [], []);
        var registered = new RegisteredRecording("rec-sleep-1", "sleep.edf", ".edf", "", 100, 305, ["C4"], "sha");
        await using var vm = new RecordingReviewViewModel(new FakeReader(Manifest(configuration), 100), catalog,
            analysisCoordinators: [new ReviewAnalysisCoordinator(new PanelProvider("rbp"))],
            algorithmClient: new HttpAlgorithmClient(http), registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        vm.Preprocessing.ReferenceChannels.Add(new ArtifactReferenceChoice("ECG1", () => { }, primaryType: "ecg"));
        vm.Preprocessing.ReferenceChannels.Add(new ArtifactReferenceChoice("ECG2", () => { }, primaryType: "ecg"));
        vm.Preprocessing.IsRemovalIca = true;
        Assert.True(vm.Preprocessing.AreScientificInputsBlocked);

        await vm.OpenAnalysisAsync(RecordingReviewViewModel.SleepStagingPanelId);
        var staging = vm.SleepStagingAnalysis;
        Assert.True(staging.HasResult);
        staging.PropertyChanged += (_, e) =>
        {
            if (e.PropertyName == nameof(staging.HasResult) && staging.HasResult) applied.TrySetResult();
        };
        staging.SelectedEegChannel = "Fp1";
        await nextRequest.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.True(staging.IsLoading);
        Assert.Empty(staging.Epochs);
        Assert.Empty(staging.CurrentProbabilities);
        Assert.Null(staging.Statistics);
        Assert.Empty(staging.ModalityBadgeText);
        next.SetResult(JsonResponse(ReviewSleepStagingTests.CreateResponse(allWake: true)));
        await applied.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.Equal(0.0, staging.Statistics!.TstMinutes);

        static HttpResponseMessage JsonResponse<T>(T response) => new(HttpStatusCode.OK)
        {
            Content = new StringContent(JsonSerializer.Serialize(response), Encoding.UTF8, "application/json"),
        };
    }
}
