using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    [Fact]
    public void Cursor_windows_use_end_anchor_and_preserve_length_at_head()
    {
        var initial = ReviewWindowResolver.FromCursor(80, 50, 100, 1);
        var moved = initial.MoveToCursor(81, 100);
        var tail = ReviewWindowResolver.FromCursor(80, 30, 100, 1);

        Assert.Equal((30d, 80d), (initial.StartSeconds, initial.EndSeconds));
        Assert.Equal((31d, 81d), (moved.StartSeconds, moved.EndSeconds));
        Assert.Equal((50d, 80d), (tail.StartSeconds, tail.EndSeconds));
        var head = ReviewWindowResolver.FromCursor(10, 30, 100, 500);
        Assert.Equal((0d, 30d), (head.StartSeconds, head.EndSeconds));
        Assert.Equal(50d, moved.DurationSeconds);
        Assert.Equal(30d, tail.DurationSeconds);
        Assert.NotNull(ReviewWindowResolver.DurationError("source_localization", 9.998, "delta"));
        Assert.Null(ReviewWindowResolver.DurationError("source_localization", 10, "delta"));
    }

    [Fact]
    public void Registry_rejects_unknown_panels_and_only_links_registered_targets()
    {
        Assert.Throws<ArgumentException>(() => ReviewPanelCursorPolicy.ResolveExecutionMode("unknown", false));
        Assert.Equal(12, ReviewLinkCapabilities.AllTargetPanelIds.Distinct().Count());
        foreach (var id in ReviewLinkCapabilities.AllTargetPanelIds)
            Assert.NotEqual(ReviewPanelExecutionMode.FullRunLookup, ReviewPanelCursorPolicy.ResolveExecutionMode(id, true));
        foreach (var id in new[] { "sleep_staging", "spectral-values", "custom-frequency-inspection",
            "faa", "iapf", "theta_beta", "brainbeat", "brainbeat_individualized", "meditation_feedback",
            "fatigue_index", "cortical_hai" })
        {
            Assert.False(ReviewLinkCapabilities.IsLinkablePanel(id));
            Assert.Equal(ReviewPanelExecutionMode.FullRunLookup, ReviewPanelCursorPolicy.ResolveExecutionMode(id, false));
        }
    }

    [Fact]
    public void Policy_MapsExecutionModesAndTwoInteractionClasses_IncludingDynamicPsdRbpStft()
    {
        Assert.Equal(ReviewPanelExecutionMode.FullRunLookup, ReviewPanelCursorPolicy.ResolveExecutionMode("psd", false));
        Assert.Equal(ReviewPanelInteractionClass.LookupFollow,
            ReviewPanelCursorPolicy.ResolveInteractionClass(ReviewPanelCursorPolicy.ResolveExecutionMode("psd", false)));
        Assert.Equal(ReviewPanelExecutionMode.OnDemandWindow, ReviewPanelCursorPolicy.ResolveExecutionMode("psd", true));
        Assert.Equal(ReviewPanelInteractionClass.WindowedManualOrFollow,
            ReviewPanelCursorPolicy.ResolveInteractionClass(ReviewPanelCursorPolicy.ResolveExecutionMode("psd", true)));

        Assert.Equal(ReviewPanelExecutionMode.FullRunLookup, ReviewPanelCursorPolicy.ResolveExecutionMode("rbp", false));
        Assert.Equal(ReviewPanelExecutionMode.OnDemandWindow, ReviewPanelCursorPolicy.ResolveExecutionMode("rbp", true));
        Assert.Equal(ReviewPanelExecutionMode.FullRunLookup, ReviewPanelCursorPolicy.ResolveExecutionMode("stft", false));
        Assert.Equal(ReviewPanelExecutionMode.OnDemandWindow, ReviewPanelCursorPolicy.ResolveExecutionMode("stft", true));

        foreach (var id in new[] { "connectivity", "specparam", "entropy", "pac", "source_localization" })
        {
            var mode = ReviewPanelCursorPolicy.ResolveExecutionMode(id, false);
            Assert.Equal(ReviewPanelExecutionMode.OnDemandWindow, mode);
            Assert.Equal(ReviewPanelInteractionClass.WindowedManualOrFollow, ReviewPanelCursorPolicy.ResolveInteractionClass(mode));
        }
        foreach (var id in new[] { "microstates", "dynamic_connectivity", "envelope_cap", "gaussian_hmm" })
        {
            var mode = ReviewPanelCursorPolicy.ResolveExecutionMode(id, false);
            Assert.Equal(ReviewPanelExecutionMode.IntervalState, mode);
            Assert.Equal(ReviewPanelInteractionClass.WindowedManualOrFollow, ReviewPanelCursorPolicy.ResolveInteractionClass(mode));
        }
        Assert.Equal(ReviewPanelExecutionMode.FullRunLookup, ReviewPanelCursorPolicy.ResolveExecutionMode("sleep_staging", false));
        Assert.Equal(ReviewPanelExecutionMode.FullRunLookup, ReviewPanelCursorPolicy.ResolveExecutionMode("faa", false));
    }

    [Fact]
    public async Task WindowedPanel_NeverRecomputesDuringPlayback_AndDisablesFollowCursorWhenTimeLocked()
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
            Guid.NewGuid().ToString("N"), "conn.edf", ".edf", "sha", 200.0, 120.0, ["O1", "O2", "Fz"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 120);
        await using var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/unified-cursor-fixture",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.SeekAsync(30);

        await vm.OpenAnalysisAsync(RecordingReviewViewModel.ConnectivityPanelId);
        var slot = vm.GetOpenSlot(RecordingReviewViewModel.ConnectivityPanelId)!;
        Assert.Equal(1, client.Calls);
        Assert.False(slot.FollowCursor);
        Assert.True(slot.IsFollowCursorEnabled);

        // Moving outside [15, 45] marks expired without recomputing
        await vm.SeekAsync(80);
        Assert.Equal(1, client.Calls);
        Assert.True(slot.IsCursorResultExpired);
        Assert.Contains("80.0", slot.ExpiredBannerText);

        // Turn FollowCursor on: recomputes immediately, clears expiration
        slot.FollowCursor = true;
        await Task.Delay(60);
        Assert.Equal(2, client.Calls);
        Assert.False(slot.IsCursorResultExpired);

        // Playback advance NEVER recomputes even with FollowCursor=true
        Assert.True(vm.HandleWindowedSlotPlaybackAdvance(slot));
        Assert.Equal(2, client.Calls);

        // Locking time window disables FollowCursor and hides expired banner
        var snap = vm.CaptureLinkSnapshot("rbp", new ReviewLinkedWindow(50, 70, 10000, 14000, 200, "test"));
        var preview = ReviewLinkCapabilities.EvaluateTarget("connectivity", snap, vm.BuildTargetRuntimeInfo("connectivity"), LinkFieldScope.TimeWindow);
        await vm.ApplyLinkBatchAsync(snap, [preview], LinkApplyMode.ApplyOnce, LinkFieldScope.None);
        Assert.False(slot.IsFollowCursorEnabled);
        Assert.False(slot.IsCursorResultExpired);

        // Unlinking time restores FollowCursor enablement
        await vm.UnlinkTargetFieldAsync("connectivity", LinkFieldScope.TimeWindow);
        Assert.True(slot.IsFollowCursorEnabled);
    }

    [Fact]
    public async Task SourcePanelOverride_LocksSourceRbpWindowAndRestoresFullRunOnUnlink()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["F3"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("F3-REF", "F3-REF", "F3", "V", true, null)], profile.Id);
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "rbp.edf", ".edf", "sha", 200.0, 120.0, ["F3"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 120);
        await using var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/source-override-fixture",
            analysisCoordinators: [coordinator], algorithmClient: new FakeConnectivityAlgorithmClient(), registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.SeekAsync(50);

        await vm.OpenAnalysisAsync("rbp");
        var rbpSlot = vm.GetOpenSlot("rbp")!;
        rbpSlot.ActiveRunRequest = new AnalysisRunRequest(
            registered.Id, "official_algorithm",
            JsonSerializer.SerializeToElement(new
            {
                algorithm_id = "rbp",
                mode = "dynamic",
                channel = "F3-REF",
                channels = new[] { "F3-REF" },
                time = new { start_s = 0.0, end_s = 120.0 },
                dynamic_window_s = 10.0,
                refresh_step_s = 1.0,
                notch_hz = 50.0,
                analysis_montage_id = montage.Id,
            }),
            "test-rbp-key");
        Assert.Equal(ReviewPanelExecutionMode.FullRunLookup, rbpSlot.ExecutionMode);

        var overrideSnap = vm.CaptureLinkSnapshot("rbp", new ReviewLinkedWindow(50.0, 70.0, 10000, 14000, 200.0, "用户显式调整区间"));
        await vm.ApplySourcePanelOverrideAsync(overrideSnap, LinkFieldScope.TimeWindow);

        Assert.True(vm.RbpAnalysis.IsWindowLocked);
        Assert.Equal(ReviewPanelExecutionMode.OnDemandWindow, rbpSlot.ExecutionMode);
        Assert.Equal(ReviewPanelInteractionClass.WindowedManualOrFollow, rbpSlot.InteractionClass);

        await vm.UnlinkTargetAsync("rbp");
        Assert.False(vm.RbpAnalysis.IsWindowLocked);
        Assert.Equal(ReviewPanelExecutionMode.FullRunLookup, rbpSlot.ExecutionMode);
    }

    [Fact]
    public async Task FollowCursor_DefersDuringPlaybackWithBanner_AndCatchesUpOnPause()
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
            Guid.NewGuid().ToString("N"), "conn-pause.edf", ".edf", "sha", 200.0, 120.0, ["O1", "O2", "Fz"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 120);
        await using var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/pause-catchup-fixture",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.SeekAsync(29.01d);

        await vm.OpenAnalysisAsync(RecordingReviewViewModel.ConnectivityPanelId);
        var slot = vm.GetOpenSlot(RecordingReviewViewModel.ConnectivityPanelId)!;
        Assert.Equal(1, client.Calls);
        Assert.Equal(0d, client.LastRequest!.StartSeconds, 2);

        // Toggle FollowCursor on at exact same clamped window: no redundant recompute
        slot.FollowCursor = true;
        Assert.Equal(1, client.Calls);

        // Start playback and move cursor to 34.4s: must NOT recompute during playback,
        // MUST show playback-deferred banner
        vm.TogglePlayback();
        vm.PreviewSeek(34.4d);
        Assert.True(vm.HandleWindowedSlotPlaybackAdvance(slot));
        Assert.Equal(1, client.Calls);
        Assert.True(slot.IsCursorResultExpired);
        Assert.Contains("暂停后", slot.ExpiredBannerText);

        // Pausing playback automatically catches up to [4.4, 34.4) and clears banner
        vm.TogglePlayback();
        await Task.Delay(60);
        Assert.Equal(2, client.Calls);
        Assert.Equal(4.4d, client.LastRequest!.StartSeconds, 2);
        Assert.False(slot.IsCursorResultExpired);
    }

    [Fact]
    public async Task FollowSource_RbpWindowUpdatesFollowTarget_AndResetClearsSpecparamFollowCursor()
    {
        // The spectral fixture emits 500 Hz windows. Use a real 10 s RBP span
        // so the accepted source meets the five-epoch connectivity minimum.
        var client = new FakeConnectivityAlgorithmClient();
        await using var vm = CursorReview(client, provider: new PanelProvider("rbp") { WindowSeconds = 10 });
        await vm.InitializeAsync();
        await vm.SeekAsync(30);

        await vm.OpenAnalysisAsync("rbp");
        await vm.OpenAnalysisAsync(RecordingReviewViewModel.ConnectivityPanelId);
        var connSlot = vm.GetOpenSlot(RecordingReviewViewModel.ConnectivityPanelId)!;
        var initialCalls = client.Calls;

        // Link connectivity to follow rbp time window
        var snap = vm.CaptureLinkSnapshot("rbp", new ReviewLinkedWindow(40, 60, 20000, 30000, 500, "test"));
        var preview = ReviewLinkCapabilities.EvaluateTarget("connectivity", snap, vm.BuildTargetRuntimeInfo("connectivity"), LinkFieldScope.TimeWindow);
        await vm.ApplyLinkBatchAsync(snap, [preview], LinkApplyMode.FollowSource, LinkFieldScope.TimeWindow);
        Assert.Equal(initialCalls + 1, client.Calls);
        Assert.Equal(40.0d, client.LastRequest!.StartSeconds, 2);

        // Move cursor and notify source changed: follower receives new window automatically
        await vm.SeekAsync(70);
        await vm.NotifyLinkSourceChangedAsync("rbp");
        Assert.Equal(initialCalls + 2, client.Calls);
        Assert.True(vm.HasAcceptedLinkSource("rbp"));
        Assert.Equal(60.0d, client.LastRequest!.StartSeconds);
        Assert.Equal(10.0d, client.LastRequest.WindowSeconds);
        Assert.False(connSlot.IsFollowCursorEnabled);
    }
}
