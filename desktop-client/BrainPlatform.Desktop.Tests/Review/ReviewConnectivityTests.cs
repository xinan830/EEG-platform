using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Channels.Api;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Shared.Controls.Topomap;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    private class FakeConnectivityAlgorithmClient : IAlgorithmClient, IConnectivityClient
    {
        public int Calls { get; private set; }
        public ConnectivityWindowRequest? LastRequest { get; private set; }
        public double UnusedTailSeconds { get; init; }
        public TaskCompletionSource<ConnectivityWindowResponse>? FirstRequestCompletion { get; set; }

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

        public Task<ConnectivityWindowResponse> ComputeConnectivityWindowAsync(
            string recordingId,
            ConnectivityWindowRequest request,
            CancellationToken cancellationToken = default)
        {
            Calls++;
            LastRequest = request;
            var response = new ConnectivityWindowResponse(
                RecordingId: recordingId,
                Metric: request.Metric,
                MetricLabel: "wPLI（抗容积传导）",
                Band: request.Band,
                BandLabel: "Alpha (8–13 Hz)",
                BandRangeHz: [8.0, 13.0],
                RequestedStartSeconds: request.StartSeconds,
                RequestedWindowSeconds: request.WindowSeconds,
                ActualStartSeconds: request.StartSeconds,
                ActualEndSeconds: request.StartSeconds + request.WindowSeconds - UnusedTailSeconds,
                SamplingRateHz: 200.0,
                Channels: ["O1", "O2", "Fz"],
                ExcludedNonCorticalChannels: ["A1"],
                Matrix:
                [
                    [0.0, 0.84, 0.22],
                    [0.84, 0.0, 0.18],
                    [0.22, 0.18, 0.0],
                ],
                Edges:
                [
                    new("O1", "O2", 0.84),
                    new("O1", "Fz", 0.22),
                    new("O2", "Fz", 0.18),
                ],
                Hubs:
                [
                    new("O1", 1.06, 0.53, "O2", 0.84),
                    new("O2", 1.02, 0.51, "O1", 0.84),
                    new("Fz", 0.40, 0.20, "O1", 0.22),
                ],
                MeanStrength: 0.413,
                MaxStrength: 0.84,
                EpochCount: 9,
                CleanEpochCount: 9,
                EpochSeconds: 2.0,
                AlgorithmVersion: "functional-connectivity-v1");
            return Calls == 1 && FirstRequestCompletion is not null
                ? FirstRequestCompletion.Task
                : Task.FromResult(response);
        }
    }

    [Fact]
    public void Connectivity_view_model_applies_response_rebuilds_threshold_and_clears()
    {
        var vm = new ConnectivityReviewAnalysisViewModel();
        var response = new ConnectivityWindowResponse(
            "rec-1", "wpli", "wPLI（抗容积传导）", "alpha", "Alpha (8–13 Hz)", [8.0, 13.0],
            5.0, 10.0, 5.0, 15.0, 200.0,
            ["O1", "O2", "Fz"], ["A1"],
            [[0.0, 0.72, 0.15], [0.72, 0.0, 0.20], [0.15, 0.20, 0.0]],
            [new("O1", "O2", 0.72), new("O2", "Fz", 0.20), new("O1", "Fz", 0.15)],
            [new("O2", 0.92, 0.46, "O1", 0.72), new("O1", 0.87, 0.435, "O2", 0.72), new("Fz", 0.0, 0.0, null, null)],
            0.357, 0.72, 5, 5, 2.0, "functional-connectivity-v4", ["Cz"]);

        vm.ApplyResponse(response);
        Assert.True(vm.HasData);
        Assert.Equal(["O1", "O2", "Fz"], vm.ElectrodeLabels);
        Assert.Equal(3, vm.HubRows.Count);
        Assert.Equal("无有效搭档", vm.HubRows[2].StrongestPartnerText);
        Assert.Contains("已排除：Cz", vm.SummaryText);
        Assert.Equal("已排除：Cz", vm.ExcludedChannelsWarningText);
        Assert.Equal("O2", vm.HubRows[0].Channel);
        Assert.Equal(1.0d, vm.HubRows[0].StrengthRatio, 3);
        Assert.Equal("0.357", vm.MeanStrengthText);
        Assert.Equal("0.720", vm.MaxStrengthText);
        Assert.Equal("1 / 3 条连边", vm.VisibleEdgeCountText);
        Assert.NotNull(vm.ConnectomePayload);
        Assert.Equal(0.30d, vm.ConnectomePayload!.Threshold);
        Assert.Equal(3, vm.ConnectomePayload.Edges.Count);
        Assert.Equal(["O1", "O2", "Fz"], vm.ConnectomePayload.Channels);

        vm.Threshold = 0.18d;
        Assert.Equal(0.18d, vm.ConnectomePayload!.Threshold);
        Assert.Equal("2 / 3 条连边", vm.VisibleEdgeCountText);
        Assert.Equal(string.Empty, vm.StatusText);

        vm.IsMatrixSelected = true;
        Assert.True(vm.IsMatrixSelected);
        Assert.False(vm.Is3DGlassBrainSelected);

        vm.Clear("已关闭");
        Assert.False(vm.HasData);
        Assert.Null(vm.ConnectomePayload);
        Assert.Empty(vm.HubRows);
        Assert.Equal("0 / 0 条连边", vm.VisibleEdgeCountText);
        Assert.Equal("已关闭", vm.StatusText);
    }

    [Fact]
    public void Topomap_3d_payload_builder_canonicalizes_edf_channel_labels()
    {
        var scalp = new ElectrodeScalpModel3D(
            "colin27", "v1", "topomap3d", 1, "head", "m", "colin27", "mesh", "sha", "gnm", "GNM", "meshsha",
            "origin", "RAS", "note", [0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1],
            [
                new ElectrodeLocation3D("Fp1", "Fp1", [1, 2, 3], "available", true, false),
                new ElectrodeLocation3D("T7", "T7", [4, 5, 6], "available", true, false),
            ],
            [[0, 0, 0]], [[0, 0, 0]]);

        var json = Topomap3DWebPayloadBuilder.BuildSceneStateJson(
            scalp, ["EEG Fp1-REF", "T3"], null, null, isPreview: false, showDim: false, windowText: null);

        using var doc = JsonDocument.Parse(json);
        var electrodes = doc.RootElement.GetProperty("electrodes");
        Assert.Equal(2, electrodes.GetArrayLength());
        Assert.Equal("EEG Fp1-REF", electrodes[0].GetProperty("label").GetString());
        Assert.Equal("Fp1", electrodes[0].GetProperty("canonical").GetString());
        Assert.Equal("T3", electrodes[1].GetProperty("label").GetString());
        Assert.Equal("T7", electrodes[1].GetProperty("canonical").GetString());
    }

    [Fact]
    public async Task Review_view_model_opens_computes_and_closes_connectivity_panel()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["F3"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("F3-REF", "F3-REF", "F3", "V", true, null)], profile.Id);
        var client = new FakeConnectivityAlgorithmClient();
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "conn.edf", ".edf", "sha", 200.0, 100.0, ["O1", "O2", "Fz"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 100);
        await using var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/connectivity-fixture",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.SeekAsync(20);

        await vm.OpenAnalysisAsync(RecordingReviewViewModel.ConnectivityPanelId);
        Assert.True(vm.IsConnectivityAnalysisPanelOpen);
        Assert.True(vm.IsConnectivitySlotOpen);
        Assert.Equal(1, client.Calls);
        Assert.Equal(0.0d, client.LastRequest!.StartSeconds, 3);
        Assert.Equal(30.0d, client.LastRequest.WindowSeconds, 3);
        Assert.Equal(3, vm.ConnectivityAnalysis.HubRows.Count);
        Assert.NotNull(vm.ConnectivityAnalysis.ConnectomePayload);

        await vm.CloseAnalysisAsync(RecordingReviewViewModel.ConnectivityPanelId);
        Assert.False(vm.IsConnectivitySlotOpen);
        Assert.Null(vm.ConnectivityAnalysis.ConnectomePayload);
    }

    [Fact]
    public async Task Connectivity_cursor_selection_recomputes_the_absolute_window()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["F3"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("F3-REF", "F3-REF", "F3", "V", true, null)], profile.Id);
        var client = new FakeConnectivityAlgorithmClient();
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "conn.edf", ".edf", "sha", 200.0, 100.0, ["O1", "O2", "Fz"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 100);
        await using var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/connectivity-cursor-fixture",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.SeekAsync(35);

        await vm.OpenAnalysisAsync(RecordingReviewViewModel.ConnectivityPanelId);
        var slot = vm.GetOpenSlot(RecordingReviewViewModel.ConnectivityPanelId)!;
        Assert.Equal(1, client.Calls);
        Assert.Equal(5.0d, client.LastRequest!.StartSeconds, 3);
        Assert.Equal(30.0d, client.LastRequest.WindowSeconds, 3);
        Assert.False(slot.FollowCursor);

        // Default FollowCursor=false: seek marks expired without recomputing
        await vm.SeekAsync(70);
        Assert.Equal(1, client.Calls);
        Assert.True(slot.IsCursorResultExpired);

        // Manual recompute updates to the new cursor window and clears expiration
        slot.RecomputeCommand!.Execute(null);
        await Task.Delay(60);
        Assert.Equal(2, client.Calls);
        Assert.Equal(40.0d, client.LastRequest!.StartSeconds, 3);
        Assert.Equal(30.0d, client.LastRequest.WindowSeconds, 3);
        Assert.False(slot.IsCursorResultExpired);

        // Enabling FollowCursor=true when cursor is already at the window end does NOT waste a duplicate request;
        // subsequent seek to 50s automatically recomputes [20, 50).
        slot.FollowCursor = true;
        Assert.Equal(2, client.Calls);
        await vm.SeekAsync(50);
        Assert.Equal(3, client.Calls);
        Assert.Equal(20.0d, client.LastRequest!.StartSeconds, 3);
        Assert.Equal(30.0d, client.LastRequest.WindowSeconds, 3);
    }

    [Fact]
    public async Task Connectivity_playback_dedup_clears_loading_state_and_reopen_recomputes()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["F3"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("F3-REF", "F3-REF", "F3", "V", true, null)], profile.Id);
        var client = new FakeConnectivityAlgorithmClient();
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "conn.edf", ".edf", "sha", 200.0, 100.0, ["O1", "O2", "Fz"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 100);
        await using var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/connectivity-dedup-fixture",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.SeekAsync(42);

        await vm.OpenAnalysisAsync(RecordingReviewViewModel.ConnectivityPanelId);
        Assert.Equal(1, client.Calls);
        Assert.Equal(string.Empty, vm.ConnectivityAnalysis.StatusText);

        vm.PreviewSeek(42.001); // Same start sample at 200 Hz.
        await vm.RefreshConnectivitySlotAsync(vm.ActiveAnalysisSlot!, playbackAdvance: true);
        Assert.Equal(1, client.Calls);
        Assert.Equal(string.Empty, vm.ConnectivityAnalysis.StatusText);
        Assert.Equal(string.Empty, vm.AnalysisPreparationText);

        await vm.CloseAnalysisAsync(RecordingReviewViewModel.ConnectivityPanelId);
        await vm.OpenAnalysisAsync(RecordingReviewViewModel.ConnectivityPanelId);
        Assert.Equal(2, client.Calls);
    }

    [Fact]
    public async Task Connectivity_refresh_coalesces_parameter_changes_behind_one_inflight_request()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["F3"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("F3-REF", "F3-REF", "F3", "V", true, null)], profile.Id);
        var client = new FakeConnectivityAlgorithmClient
        {
            FirstRequestCompletion = new TaskCompletionSource<ConnectivityWindowResponse>(
                TaskCreationOptions.RunContinuationsAsynchronously),
        };
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "conn.edf", ".edf", "sha", 200.0, 100.0, ["O1", "O2", "Fz"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 100);
        await using var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/connectivity-coalescing-fixture",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.SeekAsync(20);

        var opening = vm.OpenAnalysisAsync(RecordingReviewViewModel.ConnectivityPanelId);
        Assert.Equal(1, client.Calls);
        vm.ConnectivityAnalysis.SelectedMetric = "coherence";
        Assert.Equal(1, client.Calls);

        client.FirstRequestCompletion!.SetResult(new ConnectivityWindowResponse(
            "rec-1", "wpli", "wPLI", "alpha", "Alpha", [8, 13], 5, 30, 5, 23, 200,
            ["O1", "O2", "Fz"], [], [[0, 0, 0], [0, 0, 0], [0, 0, 0]], [], [], 0, 0, 9, 9, 2,
            "functional-connectivity-v1"));
        await opening;
        await WaitForConnectivityRefreshAsync(() => client.Calls == 2);

        Assert.Equal("coherence", client.LastRequest!.Metric);
        Assert.Equal(2, client.Calls);
    }

    private static async Task WaitForConnectivityRefreshAsync(Func<bool> predicate)
    {
        var timeout = DateTime.UtcNow.AddSeconds(3);
        while (!predicate() && DateTime.UtcNow < timeout)
            await Task.Delay(10);
        Assert.True(predicate(), "Timed out waiting for the coalesced connectivity request.");
    }
}
