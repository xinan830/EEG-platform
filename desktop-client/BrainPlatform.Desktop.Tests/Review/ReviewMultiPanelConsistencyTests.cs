using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    private sealed class DelayedTargetClient : FakeConnectivityAlgorithmClient, IDynamicConnectivityClient
    {
        public TaskCompletionSource Started { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public TaskCompletionSource Release { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);

        public async Task<DynamicConnectivityStatesResponse> ComputeDynamicConnectivityStatesAsync(
            string recordingId, DynamicConnectivityStatesRequest request, CancellationToken cancellationToken = default)
        {
            Started.TrySetResult();
            await Release.Task.WaitAsync(cancellationToken);
            return BuildSampleDynamicConnectivityResponse(recordingId, request);
        }
    }

    [Theory]
    [InlineData("seek")]
    [InlineData("pause")]
    [InlineData("band")]
    public async Task Concurrent_link_preserves_input_while_target_is_busy(string action)
    {
        var client = new DelayedTargetClient();
        await using var vm = CursorReview(client, clock: () => 0);
        await vm.InitializeAsync();
        await vm.SeekAsync(30);
        await vm.OpenAnalysisAsync("connectivity");
        vm.GetOpenSlot("connectivity")!.FollowCursor = true;
        var snap = vm.CaptureLinkSnapshot("connectivity", new ReviewLinkedWindow(50, 170, 25000, 85000, 500, "test"));
        var target = ReviewLinkCapabilities.EvaluateTarget("dynamic_connectivity", snap,
            vm.BuildTargetRuntimeInfo("dynamic_connectivity"), LinkFieldScope.TimeWindow);
        Assert.True(target.CanApply);
        var applying = vm.ApplyLinkBatchAsync(snap, [target], LinkApplyMode.ApplyOnce, LinkFieldScope.None);
        try
        {
            await client.Started.Task.WaitAsync(TimeSpan.FromSeconds(3));
            vm.FocusAnalysisSlot("connectivity");
            if (action == "band")
            {
                vm.ConnectivityAnalysis.SelectedBand = "beta";
                Assert.Throws<InvalidOperationException>(() => vm.CaptureFrozenComparisonSide("A"));
            }
            else
            {
                if (action == "pause") vm.TogglePlayback();
                await vm.SeekAsync(120);
                if (action == "pause") vm.TogglePlayback();
            }
            await WaitForCursorStateAsync(() => client.Calls == 2 && vm.GetOpenSlot("connectivity")!.HasComputedWindowRange);
        }
        finally
        {
            client.Release.TrySetResult();
            await applying;
        }
        var frozen = vm.CaptureFrozenComparisonSide("A");
        Assert.Equal(action == "band" ? "beta" : "alpha", client.LastRequest!.Band);
        Assert.Equal(action == "band" ? 15d : 105d, client.LastRequest.StartSeconds);
        Assert.Equal(client.LastRequest.Band, frozen.Band);
        Assert.Equal(client.LastRequest.StartSeconds, frozen.StartSeconds);
    }

    [Theory]
    [InlineData("closed")]
    [InlineData("open")]
    [InlineData("locked")]
    public async Task Restored_layout_uses_saved_inputs_for_calculation_and_comparison(string initial)
    {
        var client = new FakeConnectivityAlgorithmClient();
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        await vm.SeekAsync(60);
        if (initial == "open") await vm.OpenAnalysisAsync("connectivity");
        if (initial == "locked")
        {
            var snap = vm.CaptureLinkSnapshot("rbp", new ReviewLinkedWindow(10, 40, 5000, 20000, 500, "test"));
            var target = ReviewLinkCapabilities.EvaluateTarget("connectivity", snap,
                vm.BuildTargetRuntimeInfo("connectivity"), LinkFieldScope.TimeWindow);
            await vm.ApplyLinkBatchAsync(snap, [target], LinkApplyMode.ApplyOnce, LinkFieldScope.None);
            Assert.True(vm.HasLockedWindow("connectivity"));
        }
        var before = client.Calls;
        var layout = SyncWorkbenchLayout.CreateDefaultFourPanelPreset() with
        {
            TimeSourcePanelId = "connectivity", OptionalBandId = "beta",
            Panels = [new("connectivity", "static_matrix", LinkFieldScope.None, false, 20, "beta")]
        };
        await vm.RestoreSyncLayoutAsync(layout);
        Assert.Null(vm.SyncLayoutWarning);
        Assert.False(vm.HasLockedWindow("connectivity"));
        Assert.Equal(before + 1, client.Calls);
        Assert.Equal("beta", client.LastRequest!.Band);
        Assert.Equal(20, client.LastRequest.WindowSeconds);
        var frozen = vm.CaptureFrozenComparisonSide("A");
        Assert.Equal("beta", frozen.Band);
        Assert.Equal(50, frozen.StartSeconds);
        Assert.Equal(70, frozen.EndSeconds);
    }

    [Fact]
    public async Task Uncomputed_input_cannot_relabel_an_existing_result()
    {
        var client = new FakeConnectivityAlgorithmClient();
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        await vm.SeekAsync(30);
        await vm.OpenAnalysisAsync("connectivity");
        using (vm.LinkCoordinator.BeginProgrammaticSync())
            vm.ConnectivityAnalysis.SelectedBand = "beta";
        Assert.Equal("alpha", client.LastRequest!.Band);
        Assert.False(vm.BuildTargetRuntimeInfo("connectivity").HasExistingResult);
        Assert.Throws<InvalidOperationException>(() => vm.CaptureFrozenComparisonSide("A"));
    }

    [Fact]
    public async Task Reapplying_link_checks_actual_band_after_manual_override()
    {
        var client = new FakeConnectivityAlgorithmClient();
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        await vm.SeekAsync(60);
        var band = new ReviewLinkedBand("alpha", 8, 13, null, "bandpass", "Alpha");
        var snap = vm.CaptureLinkSnapshot("rbp", new ReviewLinkedWindow(50, 70, 25000, 35000, 500, "test"), band);
        var scope = LinkFieldScope.TimeWindow | LinkFieldScope.FrequencyBand;
        ReviewLinkTargetPreview Preview() => ReviewLinkCapabilities.EvaluateTarget(
            "connectivity", snap, vm.BuildTargetRuntimeInfo("connectivity"), scope);
        await vm.ApplyLinkBatchAsync(snap, [Preview()], LinkApplyMode.ApplyOnce, LinkFieldScope.None);
        Assert.Equal("alpha", client.LastRequest!.Band);
        await vm.ApplyLinkBatchAsync(snap, [Preview()], LinkApplyMode.ApplyOnce, LinkFieldScope.None);
        Assert.Equal(1, client.Calls);
        var oldPreview = Preview();
        Assert.Equal(LinkTargetDecision.ReuseResult, oldPreview.Decision);
        vm.ConnectivityAnalysis.SelectedBand = "beta";
        await WaitForCursorStateAsync(() => client.Calls == 2 && vm.GetOpenSlot("connectivity")!.HasComputedWindowRange);
        Assert.Equal("beta", client.LastRequest.Band);
        Assert.True(vm.HasLockedWindow("connectivity"));
        Assert.False(vm.GetOpenSlot("connectivity")!.CanUnlinkBand);
        Assert.NotEqual(LinkTargetDecision.ReuseResult, Preview().Decision);
        await vm.ApplyLinkBatchAsync(snap, [oldPreview], LinkApplyMode.ApplyOnce, LinkFieldScope.None);
        Assert.Equal(3, client.Calls);
        Assert.Equal("alpha", client.LastRequest.Band);
        Assert.Equal("alpha", vm.CaptureFrozenComparisonSide("A").Band);
    }

    [Theory]
    [InlineData("dynamic_connectivity")]
    [InlineData("gaussian_hmm")]
    [InlineData("envelope_cap")]
    public async Task Pause_between_ticks_publishes_final_sample_without_resolving(string panel)
    {
        var (client, calls) = TrackedWindowClient(panel);
        double clock = 0;
        await using var vm = CursorReview(client, clock: () => clock);
        await vm.InitializeAsync();
        await vm.SeekAsync(60.96);
        await vm.OpenAnalysisAsync(panel);
        double Indicator() => panel switch
        {
            "gaussian_hmm" => vm.GaussianHmmAnalysis.CursorSeconds,
            "dynamic_connectivity" => vm.DynamicConnectivityAnalysis.CursorSeconds,
            _ => vm.EnvelopeCapAnalysis.CursorSeconds
        };
        vm.TogglePlayback();
        clock = 0.02;
        vm.TickPlayback();
        Assert.Equal(vm.PositionSeconds, Indicator());
        clock = 0.05;
        vm.TogglePlayback();
        Assert.Equal(1, calls());
        Assert.Equal(61.01, vm.PositionSeconds, 3);
        Assert.Equal(vm.PositionSeconds, Indicator());
    }
}
