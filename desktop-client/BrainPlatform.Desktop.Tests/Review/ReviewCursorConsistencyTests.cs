using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;
using static BrainPlatform.Desktop.Tests.Review.ReviewSpectralFixture;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    [Theory]
    [InlineData("connectivity")]
    [InlineData("specparam")]
    [InlineData("pac")]
    [InlineData("entropy")]
    [InlineData("microstates")]
    [InlineData("dynamic_connectivity")]
    [InlineData("envelope_cap")]
    [InlineData("gaussian_hmm")]
    [InlineData("source_localization")]
    public async Task Playing_click_and_drag_defer_window_request_until_pause(string panel)
    {
        var (client, calls) = TrackedWindowClient(panel);
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        await vm.SeekAsync(80);
        await vm.OpenAnalysisAsync(panel);
        var slot = vm.GetOpenSlot(panel)!;
        Assert.False(slot.FollowCursor);
        Assert.Equal(1, calls());

        await vm.SeekAsync(110);
        vm.BeginTimelineDrag();
        vm.PreviewSeek(150);
        vm.EndTimelineDrag();
        Assert.Equal(1, calls());
        slot.FollowCursor = true;
        await WaitForCursorStateAsync(() => calls() == 2);
        vm.TogglePlayback();
        vm.TickPlayback();
        await vm.NavigateFromTrackClickAsync(170);
        Assert.Equal(2, calls());
        vm.BeginTimelineDrag();
        vm.PreviewSeek(190);
        vm.EndTimelineDrag();
        Assert.True(vm.IsPlaying);
        Assert.Equal(2, calls());
        vm.TogglePlayback();
        await WaitForCursorStateAsync(() => calls() == 3);
    }

    [Fact]
    public async Task Invalid_delta_cannot_freeze_previous_connectivity_result()
    {
        await using var vm = CursorReview(new FakeConnectivityAlgorithmClient());
        await vm.InitializeAsync();
        await vm.SeekAsync(30);
        await vm.OpenAnalysisAsync("connectivity");
        Assert.Equal(15, vm.CaptureFrozenComparisonSide("A").StartSeconds);
        vm.ConnectivityAnalysis.SelectedWindowSeconds = 10;
        vm.ConnectivityAnalysis.SelectedBand = "delta";
        Assert.Throws<InvalidOperationException>(() => vm.CaptureFrozenComparisonSide("A"));
        await WaitForCursorStateAsync(() => !vm.ConnectivityAnalysis.HasData);
        Assert.Throws<InvalidOperationException>(() => vm.CaptureFrozenComparisonSide("A"));
        vm.ConnectivityAnalysis.SelectedBand = "alpha";
        await WaitForCursorStateAsync(() => vm.ConnectivityAnalysis.HasData);
        Assert.Equal(25, vm.CaptureFrozenComparisonSide("A").StartSeconds);
    }

    [Fact]
    public async Task Same_clamped_window_is_not_recomputed_and_late_response_keeps_playback_banner()
    {
        var client = new FakeConnectivityAlgorithmClient();
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        await vm.SeekAsync(2);
        await vm.OpenAnalysisAsync("connectivity");
        var slot = vm.GetOpenSlot("connectivity")!;
        slot.FollowCursor = true;
        await vm.SeekAsync(3);
        Assert.Equal(0, client.LastRequest!.StartSeconds);
        Assert.Equal(1, client.Calls);
        vm.TogglePlayback();
        vm.PreviewSeek(80);
        vm.HandleWindowedSlotPlaybackAdvance(slot);
        slot.SetComputedWindowRange(0, 30, vm.PositionSeconds);
        Assert.True(slot.IsCursorResultExpired);
        Assert.Contains("暂停后", slot.ExpiredBannerText);
    }

    [Theory]
    [InlineData("psd")]
    [InlineData("rbp")]
    [InlineData("stft")]
    public async Task Preprocessing_rebuild_keeps_exact_lock_and_unlink_uses_new_config(string panel)
    {
        await using var vm = CursorReview(new FakeConnectivityAlgorithmClient(), panel);
        await vm.InitializeAsync();
        await vm.SeekAsync(30);
        await vm.OpenAnalysisAsync(panel);
        var slot = vm.GetOpenSlot(panel)!;
        var original = slot.ActiveRunRequest!.Config;
        var snap = vm.CaptureLinkSnapshot("connectivity", new ReviewLinkedWindow(50, 70, 25000, 35000, 500, "test"));
        var target = ReviewLinkCapabilities.EvaluateTarget(panel, snap, vm.BuildTargetRuntimeInfo(panel), LinkFieldScope.TimeWindow);
        Assert.True(target.CanApply);
        await vm.ApplyLinkBatchAsync(snap, [target], LinkApplyMode.ApplyOnce, LinkFieldScope.None);
        vm.Preprocessing.ArtifactPolicy = "reject";
        vm.Preprocessing.PeakToPeakUv = 310;
        await WaitForCursorStateAsync(() => !slot.IsStale && slot.ActiveRunRequest is { } current &&
            current.Config.TryGetProperty("preprocessing", out var prep) &&
            prep.GetProperty("artifact_rejection").GetProperty("peak_to_peak_uv").GetDouble() == 310);
        Assert.True(vm.HasLockedWindow(panel));
        var locked = slot.ActiveRunRequest!.Config;
        Assert.Equal(20, locked.GetProperty("dynamic_window_s").GetDouble());
        Assert.Equal(50, locked.GetProperty("time").GetProperty("start_s").GetDouble());
        Assert.Equal(70, locked.GetProperty("time").GetProperty("end_s").GetDouble());

        await vm.UnlinkTargetFieldAsync(panel, LinkFieldScope.TimeWindow);
        Assert.False(vm.HasLockedWindow(panel));
        var unlocked = slot.ActiveRunRequest!.Config;
        Assert.Equal(original.GetProperty("time").GetRawText(), unlocked.GetProperty("time").GetRawText());
        Assert.Equal(5, unlocked.GetProperty("dynamic_window_s").GetDouble());
        Assert.Equal(locked.GetProperty("preprocessing").GetRawText(), unlocked.GetProperty("preprocessing").GetRawText());
    }

    [Fact]
    public async Task Stft_channel_only_link_keeps_cursor_live()
    {
        var catalog = new RecordingMontageCatalogResult(null, AcquisitionMontageStatus.MissingSnapshot,
            new RawSignalViewDefinition(["F3", "F7"]), [], []);
        var provider = new PanelProvider("stft");
        await using var vm = new RecordingReviewViewModel(new FakeReader(Manifest(Configuration()), 100), catalog,
            recordingDirectory: "_temp/stft-review-fixture", analysisCoordinators: [new ReviewAnalysisCoordinator(provider)]);
        await vm.InitializeAsync();
        await vm.SeekAsync(30);
        await vm.OpenAnalysisAsync("stft");
        var slot = vm.GetOpenSlot("stft")!;
        var snap = vm.CaptureLinkSnapshot("psd") with { FocusChannel = "F7" };
        var target = ReviewLinkCapabilities.EvaluateTarget("stft", snap, vm.BuildTargetRuntimeInfo("stft"), LinkFieldScope.FocusChannel);
        Assert.Equal("F7", target.EffectiveFocusChannel);
        await vm.ApplyLinkBatchAsync(snap, [target], LinkApplyMode.ApplyOnce, LinkFieldScope.None);
        Assert.False(slot.CanUnlinkTime);
        Assert.True(slot.CanUnlinkChannel);
        var before = provider.Loads;
        await vm.SeekAsync(70);
        await WaitForCursorStateAsync(() => provider.Loads > before);
        Assert.Equal("F7", slot.ActiveRunRequest!.Config.GetProperty("channel").GetString());
    }

    [Theory]
    [InlineData("custom-frequency-inspection")]
    [InlineData("spectral-values")]
    public async Task Psd_lock_does_not_freeze_independent_spectral_views(string panel)
    {
        var psd = new SpectralProvider("psd") { AlignWindowToStep = true };
        var rbp = new SpectralProvider("rbp") { AlignWindowToStep = true };
        await using var vm = SpectralReview(psd, rbp);
        await vm.InitializeAsync();
        await vm.SeekAsync(20.352);
        await vm.OpenAnalysisAsync(panel);
        Task Ready(string id) => panel == "spectral-values" ? SpectralReady(vm, id) : CustomFrequencyReady(vm, id);
        await Ready("psd-10000");
        await vm.OpenAnalysisAsync("psd");
        var snap = vm.CaptureLinkSnapshot("rbp", new ReviewLinkedWindow(40, 50, 20000, 25000, 500, "test"));
        var target = ReviewLinkCapabilities.EvaluateTarget("psd", snap, vm.BuildTargetRuntimeInfo("psd"), LinkFieldScope.TimeWindow);
        await vm.ApplyLinkBatchAsync(snap, [target], LinkApplyMode.ApplyOnce, LinkFieldScope.None);
        Assert.False(vm.GetOpenSlot(panel)!.CanUnlinkTime);
        Assert.False(vm.GetOpenSlot(panel)!.LinkCommand.CanExecute(null));
        vm.BeginTimelineDrag();
        vm.PreviewSeek(75);
        vm.EndTimelineDrag();
        await Ready("psd-37500");
        await vm.CloseAnalysisAsync(panel);
        Assert.True(vm.HasLockedWindow("psd"));
    }

    [Theory]
    [InlineData("connectivity")]
    [InlineData("psd")]
    [InlineData("rbp")]
    [InlineData("stft")]
    public async Task Opening_linked_target_sends_only_the_final_window(string panel)
    {
        var client = new FakeConnectivityAlgorithmClient();
        var provider = new PanelProvider(panel == "connectivity" ? "rbp" : panel);
        await using var vm = CursorReview(client, provider: provider);
        await vm.InitializeAsync();
        await vm.SeekAsync(30);
        var snapshot = vm.CaptureLinkSnapshot(panel == "connectivity" ? "rbp" : "connectivity",
            new ReviewLinkedWindow(50, 70, 25000, 35000, 500, "test"));
        var target = ReviewLinkCapabilities.EvaluateTarget(panel, snapshot, vm.BuildTargetRuntimeInfo(panel), LinkFieldScope.TimeWindow);
        Assert.True(target.CanApply);
        await vm.ApplyLinkBatchAsync(snapshot, [target], LinkApplyMode.ApplyOnce, LinkFieldScope.None);
        Assert.True(vm.HasLockedWindow(panel));
        if (panel == "connectivity")
        {
            Assert.Equal(1, client.Calls);
            Assert.Equal(50, client.LastRequest!.StartSeconds);
        }
        else
        {
            var config = Assert.Single(provider.Configurations);
            Assert.Equal(50, config.GetProperty("time").GetProperty("start_s").GetDouble());
            Assert.Equal(70, config.GetProperty("time").GetProperty("end_s").GetDouble());
        }
    }

    private static RecordingReviewViewModel CursorReview(IAlgorithmClient client, string adapter = "rbp", PanelProvider? provider = null,
        Func<double>? clock = null)
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["F3"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("F3-REF", "F3-REF", "F3", "V", true, null)], profile.Id);
        var coordinator = new ReviewAnalysisCoordinator(provider ?? new PanelProvider(adapter) { MontageCatalogue = [montage] });
        var recording = new RegisteredRecording(Guid.NewGuid().ToString("N"), "cursor.edf", ".edf", "sha", 500, 300,
            ["F3"], "r1", [montage]);
        return new RecordingReviewViewModel(new FakeReader(Manifest(configuration), 300), catalog,
            playbackClockSeconds: clock, recordingDirectory: "_temp/unified-cursor-fixture", analysisCoordinators: [coordinator],
            algorithmClient: client, registeredAnalysisRecording: recording);
    }

    private static (IAlgorithmClient, Func<int>) TrackedWindowClient(string panel)
    {
        static (IAlgorithmClient, Func<int>) Track<T>(T client, Func<T, int> count) where T : IAlgorithmClient =>
            (client, () => count(client));
        return panel switch
        {
            "connectivity" => Track(new FakeConnectivityAlgorithmClient(), c => c.Calls),
            "specparam" => Track(new FakeSpecparamAlgorithmClient(), c => c.Calls),
            "pac" => Track(new FakePacAlgorithmClient(), c => c.Calls),
            "entropy" => Track(new FakeEntropyAlgorithmClient(), c => c.Calls),
            "microstates" => Track(new FakeMicrostatesAlgorithmClient(), c => c.Calls),
            "dynamic_connectivity" => Track(new FakeDynamicConnectivityClient(), c => c.Calls),
            "envelope_cap" => Track(new FakeEnvelopeCapClient(), c => c.Calls),
            "gaussian_hmm" => Track(new FakeGaussianHmmClient(), c => c.Calls),
            "source_localization" => Track(new FakeSourceLocalizationClient
            {
                GateToReturn = new("template-source-gate-v5", true, true, true, true, true, "SOURCE_MODEL_READY",
                    "ok", "test", "fsaverage-ico5-bem3-sloreta-v1", "v1", "source_model", [], false, "manifest-sha")
            }, c => c.AnalyzeCalls),
            _ => throw new ArgumentOutOfRangeException(nameof(panel))
        };
    }

    private static async Task WaitForCursorStateAsync(Func<bool> ready)
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(4));
        while (!ready()) await Task.Delay(10, timeout.Token);
    }
}
