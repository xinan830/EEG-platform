using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    [Fact]
    public async Task Independent_window_larger_than_recording_never_submits_a_shortened_request()
    {
        var client = new FakeConnectivityAlgorithmClient();
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        vm.ConnectivityAnalysis.SelectedWindowSeconds = 301;
        await vm.OpenAnalysisAsync("connectivity");
        Assert.Equal(0, client.Calls);
        Assert.Contains("超出录音时长", vm.GetOpenSlot("connectivity")!.DispatchNotice);
    }

    [Theory]
    [InlineData(6.016, 16.016, 10, 0)]
    [InlineData(50, 91, 41, 1)]
    public async Task Linked_solver_preserves_outer_samples_when_relinking(
        double start, double stop, double duration, double tail)
    {
        var client = new FakeConnectivityAlgorithmClient { UnusedTailSeconds = tail };
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        await vm.OpenAnalysisAsync("rbp");
        var snap = vm.CaptureLinkSnapshot("rbp", new(start, stop, null, null, 500, "test"));
        var targets = vm.PreviewLinks(snap, ["connectivity"], LinkFieldScope.TimeWindow);
        await vm.ApplyLinkBatchAsync(snap, targets, LinkApplyMode.ApplyOnce, LinkFieldScope.TimeWindow);
        Assert.Equal(duration, client.LastRequest!.WindowSeconds);
        Assert.True(vm.HasAcceptedLinkSource("connectivity"));
        var next = vm.CaptureLinkSnapshot("connectivity");
        Assert.Equal(snap.Window.StartSample, next.Window.StartSample);
        Assert.Equal(snap.Window.EndSample, next.Window.EndSample);
        Assert.Equal(stop - tail, vm.GetOpenSlot("connectivity")!.CompletedWindow!.EndSeconds, 8);
        if (tail > 0)
        {
            Assert.Contains("末尾 1 s 未参与统计", vm.ConnectivityAnalysis.CurrentRangeText);
            var preview = Assert.Single(vm.PreviewLinks(next, ["psd"], LinkFieldScope.TimeWindow));
            Assert.Equal(stop, preview.EffectiveWindow!.EndSeconds);
        }
    }

    [Fact]
    public async Task Initial_link_dispatch_does_not_wait_for_the_first_slow_target()
    {
        var client = new RbpLinkClient { SlowSolve = new(TaskCreationOptions.RunContinuationsAsynchronously) };
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        await vm.SeekAsync(32);
        await vm.OpenAnalysisAsync("rbp");
        var snapshot = vm.CaptureLinkSnapshot("rbp", new(50, 80, null, null, 500, "test"));
        var previews = vm.PreviewLinks(snapshot, ["source_localization", "connectivity"], LinkFieldScope.TimeWindow);
        var apply = vm.ApplyLinkBatchAsync(snapshot, previews, LinkApplyMode.FollowSource, LinkFieldScope.TimeWindow);
        try
        {
            await WaitForCursorStateAsync(() => client.Calls == 1 && client.SourceRequests.Count == 1);
            Assert.False(apply.IsCompleted);
            Assert.Equal(50, client.LastRequest!.StartSeconds);
            Assert.Equal(50, client.SourceRequests[0].StartSeconds);
        }
        finally { client.SlowSolve.TrySetCanceled(); }
        await apply;
        await vm.CloseAnalysisAsync("rbp");
        Assert.Equal(ReviewTimeControl.Frozen, vm.GetOpenSlot("connectivity")!.TimeControl);
        await vm.UnlinkTargetAsync("connectivity");
        Assert.Equal(ReviewTimeControl.Independent, vm.GetOpenSlot("connectivity")!.TimeControl);
    }

    [Fact]
    public void LinkedCursor_moves_to_cursor_end_on_exact_sample_grid()
    {
        var window = new ReviewLinkedWindow(50, 80, null, null, 500, "30 s");
        var exact = window.MoveToCursor(45.004, 300);
        var earlier = window.MoveToCursor(Math.BitDecrement(45.004), 300);
        var odd = (window with { EndSeconds = 80.002 }).MoveToCursor(45.005, 300);
        Assert.Equal(7502L, exact.StartSample);
        Assert.Equal(7501L, earlier.StartSample);
        Assert.Equal(7501L, odd.StartSample);
        Assert.Equal(22502L, odd.EndSample);
    }

    [Theory]
    [InlineData(45, 55, 44, 54)]
    [InlineData(50, 80, 24, 54)]
    [InlineData(50, 90, 14, 54)]
    [InlineData(30, 80, 31, 81)]
    public async Task LinkedCursor_moves_explicit_rbp_and_both_solvers_together(
        int start, int end, double movedStart, double movedEnd)
    {
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        await vm.SeekAsync(32);
        await vm.OpenAnalysisAsync("rbp");
        var dialog = RbpDialog(vm);
        dialog.StartSecondsText = start.ToString();
        dialog.EndSecondsText = end.ToString();
        dialog.FollowSource = true;
        await dialog.ApplySelectedAsync();
        Assert.Empty(dialog.OverrideError);
        Assert.Equal(end, vm.PositionSeconds);
        Assert.Equal(start, client.LastRequest!.StartSeconds);
        var target = vm.GetOpenSlot("connectivity")!;
        Assert.True(target.DisplayFollowCursor);
        Assert.False(target.IsFollowCursorEnabled);
        Assert.Contains("跟随主游标", target.LinkBannerText);
        Assert.Single(client.SourceRequests);
        await vm.SeekAsync(movedEnd);
        await WaitForCursorStateAsync(() => client.Calls >= 2 && client.SourceRequests.Count >= 2);
        Assert.Equal((movedStart, movedEnd), vm.RbpAnalysis.DisplayedWindowRange);
        Assert.Equal(movedStart, client.LastRequest.StartSeconds);
        Assert.Equal(end - start, client.LastRequest.WindowSeconds);
        var source = client.SourceRequests.Last();
        Assert.Equal((movedStart, movedEnd), (source.StartSeconds, source.EndSeconds));
        await vm.SeekAsync(movedEnd);
        Assert.Equal(2, client.Calls);
        Assert.Equal(2, client.SourceRequests.Count);

        await vm.UnlinkTargetAsync("source_localization");
        await vm.UnlinkTargetFieldAsync("connectivity", LinkFieldScope.TimeWindow);
        Assert.False(target.DisplayFollowCursor);
        Assert.True(target.IsFollowCursorEnabled);
        await vm.SeekAsync(92);
        Assert.Equal((movedStart, movedEnd), vm.RbpAnalysis.DisplayedWindowRange);
    }

    [Fact]
    public async Task LinkedCursor_defers_cap_until_release_and_pause_and_keeps_span_at_edges()
    {
        var client = new FakeEnvelopeCapClient();
        await using var vm = CursorReview(client, clock: () => 0);
        await vm.InitializeAsync();
        await vm.SeekAsync(32);
        await vm.OpenAnalysisAsync("rbp");
        var dialog = new AnalysisLinkDialogViewModel(vm, "rbp")
            { EndSecondsText = "80", StartSecondsText = "80", FollowSource = true };
        Assert.NotEmpty(dialog.OverrideError);
        dialog.StartSecondsText = "50";
        foreach (var target in dialog.Targets) target.IsSelected = target.TargetPanelId == "envelope_cap";
        await dialog.ApplySelectedAsync();
        Assert.Empty(dialog.OverrideError);
        Assert.Equal(1, client.Calls);
        vm.BeginTimelineDrag();
        vm.PreviewSeek(120);
        vm.PreviewSeek(4);
        Assert.Equal(1, client.Calls);
        vm.EndTimelineDrag();
        await WaitForCursorStateAsync(() => client.Calls >= 2);
        Assert.Equal(0d, client.LastRequest!.StartSeconds);
        Assert.Equal(30d, client.LastRequest.EndSeconds);
        vm.TogglePlayback();
        await vm.SeekAsync(292);
        Assert.Equal(2, client.Calls);
        vm.TogglePlayback();
        await WaitForCursorStateAsync(() => client.Calls >= 3);
        Assert.Equal(262d, client.LastRequest.StartSeconds);
        Assert.Equal(292d, client.LastRequest.EndSeconds);
        Assert.Equal(3, client.Calls);
        await vm.SeekAsync(54.002);
        await WaitForCursorStateAsync(() => client.Calls == 4);
        Assert.Equal(24.002, client.LastRequest.StartSeconds);
        Assert.Equal(54.002, client.LastRequest.EndSeconds);
    }

    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task LinkedCursor_drag_cancels_pending_follower_and_retries_the_same_window(bool overrideSource)
    {
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        await vm.OpenAnalysisAsync("rbp");
        await vm.SeekAsync(32);
        var dialog = overrideSource ? RbpDialog(vm) : new AnalysisLinkDialogViewModel(vm, "rbp");
        foreach (var target in dialog.Targets)
            target.IsSelected = target.TargetPanelId == "source_localization";
        dialog.FollowSource = true;
        await dialog.ApplySelectedAsync();
        var gate = client.SlowSolve = new(TaskCreationOptions.RunContinuationsAsynchronously);
        try
        {
            await vm.SeekAsync(100);
            await WaitForCursorStateAsync(() => client.SourceRequests.Count == 2);
            var token = client.SourceTokens.Last();
            vm.BeginTimelineDrag();
            Assert.True(token.IsCancellationRequested);
            vm.PreviewSeek(100);
            client.SlowSolve = null;
            vm.EndTimelineDrag();
            await WaitForCursorStateAsync(() => client.SourceRequests.Count == 3);
            var latest = client.SourceRequests.Last();
            Assert.Equal(overrideSource ? (70d, 100d) : (95d, 100d), (latest.StartSeconds, latest.EndSeconds));
        }
        finally { gate.TrySetCanceled(); }
    }

    [Fact]
    public async Task LinkedCursor_drag_keeps_a_fixed_window_request_running()
    {
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        await vm.SeekAsync(32);
        await vm.OpenAnalysisAsync("rbp");
        var dialog = RbpDialog(vm);
        var gate = client.SlowSolve = new(TaskCreationOptions.RunContinuationsAsynchronously);
        var apply = dialog.ApplySelectedAsync();
        try
        {
            await WaitForCursorStateAsync(() => client.SourceRequests.Count == 1);
            var token = client.SourceTokens.Single();
            vm.BeginTimelineDrag();
            vm.PreviewSeek(100);
            Assert.False(token.IsCancellationRequested);
            vm.EndTimelineDrag();
            Assert.Single(client.SourceRequests);
        }
        finally
        {
            gate.TrySetCanceled();
            await apply;
        }
    }

    [Fact]
    public async Task LinkedCursor_drag_cancels_source_map_and_moves_without_waiting_for_it()
    {
        var client = new RbpLinkClient();
        var provider = new MappedRbpProvider { IgnoreTopomapCancellation = true };
        await using var vm = CursorReview(client, provider: provider);
        await vm.InitializeAsync();
        await vm.SeekAsync(32);
        await vm.OpenAnalysisAsync("rbp");
        vm.RbpAnalysis.SelectedChart = "脑电地形图";
        var dialog = RbpDialog(vm);
        dialog.EndSecondsText = "70";
        dialog.FollowSource = true;
        await dialog.ApplySelectedAsync();
        provider.PendingWindowStartSeconds = 70;
        provider.PendingWindowEndSeconds = 90;
        await vm.SeekAsync(90);
        var slot = vm.GetOpenSlot("rbp")!;
        var pendingMap = slot.PendingTopomap;
        var token = slot.TopomapCancellation!.Token;
        try
        {
            vm.BeginTimelineDrag();
            Assert.True(token.IsCancellationRequested);
            vm.PreviewSeek(100);
            vm.EndTimelineDrag();
            await WaitForCursorStateAsync(() => client.LastRequest?.StartSeconds == 80);
            Assert.False(pendingMap.IsCompleted);
            provider.Pending.TrySetResult(MappedRbpProvider.Map(70, 90));
            await pendingMap;
            Assert.Equal((80d, 100d), vm.RbpAnalysis.DisplayedWindowRange);
            Assert.Equal(2, client.Calls);
        }
        finally { provider.Pending.TrySetResult(MappedRbpProvider.Map(70, 90)); }
    }

    [Fact]
    public async Task LinkedCursor_unlink_source_releases_pending_motion_before_old_map_returns()
    {
        var client = new RbpLinkClient();
        var provider = new MappedRbpProvider { IgnoreTopomapCancellation = true };
        await using var vm = CursorReview(client, provider: provider);
        await vm.InitializeAsync();
        await vm.SeekAsync(32);
        await vm.OpenAnalysisAsync("rbp");
        vm.RbpAnalysis.SelectedChart = "脑电地形图";
        var dialog = RbpDialog(vm);
        dialog.EndSecondsText = "70";
        dialog.FollowSource = true;
        await dialog.ApplySelectedAsync();
        provider.PendingWindowStartSeconds = 70;
        provider.PendingWindowEndSeconds = 90;
        await vm.SeekAsync(90);
        var pendingMap = vm.GetOpenSlot("rbp")!.PendingTopomap;
        Assert.False(pendingMap.IsCompleted);
        try
        {
            await vm.UnlinkTargetAsync("rbp");
            await vm.SeekAsync(100);
            await WaitForCursorStateAsync(() => client.SourceRequests.Last().StartSeconds == 95);
            Assert.Equal((95d, 100d), vm.RbpAnalysis.DisplayedWindowRange);
            Assert.False(pendingMap.IsCompleted);
            var calls = client.SourceRequests.Count;
            provider.Pending.TrySetResult(MappedRbpProvider.Map(70, 90));
            await pendingMap;
            Assert.Equal(calls, client.SourceRequests.Count);
            Assert.Equal(95d, client.SourceRequests.Last().StartSeconds);
        }
        finally { provider.Pending.TrySetResult(MappedRbpProvider.Map(70, 90)); }
    }

    [Fact]
    public async Task LinkedCursor_does_not_wait_for_3d_before_updating_connectivity()
    {
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        await vm.SeekAsync(32);
        await vm.OpenAnalysisAsync("rbp");
        var dialog = RbpDialog(vm);
        dialog.FollowSource = true;
        await dialog.ApplySelectedAsync();
        Assert.Contains("跟随主游标", vm.RbpAnalysis.LockedWindowText);
        var gate = client.SlowSolve = new(TaskCreationOptions.RunContinuationsAsynchronously);
        try
        {
            await vm.SeekAsync(100);
            await WaitForCursorStateAsync(() => client.SourceRequests.Count == 2 && client.Calls == 2);
            Assert.Equal(70d, client.LastRequest!.StartSeconds);
            client.SlowSolve = null;
            await vm.SeekAsync(135);
            await WaitForCursorStateAsync(() => client.SourceRequests.Count == 3 && client.Calls == 3);
            Assert.Equal(105d, client.LastRequest.StartSeconds);
            Assert.Equal(105d, client.SourceRequests.Last().StartSeconds);
        }
        finally { gate.TrySetCanceled(); }
    }

    [Fact]
    public async Task LinkedCursor_discards_superseded_map_and_retries_a_failed_source()
    {
        var client = new RbpLinkClient();
        var provider = new MappedRbpProvider();
        await using var vm = CursorReview(client, provider: provider);
        await vm.InitializeAsync();
        await vm.SeekAsync(32);
        await vm.OpenAnalysisAsync("rbp");
        vm.RbpAnalysis.SelectedChart = "脑电地形图";
        var dialog = RbpDialog(vm);
        dialog.EndSecondsText = "70";
        dialog.FollowSource = true;
        await dialog.ApplySelectedAsync();
        Assert.Equal(1, client.Calls);
        provider.PendingWindowStartSeconds = 70;
        provider.PendingWindowEndSeconds = 90;
        await vm.SeekAsync(90); // [70,90) map still loading
        var pending = vm.GetOpenSlot("rbp")!.PendingTopomap;
        Assert.False(pending.IsCompleted);
        await vm.SeekAsync(100);
        provider.Pending.TrySetResult(MappedRbpProvider.Map(70, 90));
        await pending.WaitAsync(TimeSpan.FromSeconds(4));
        await WaitForCursorStateAsync(() => client.Calls >= 2);
        Assert.Equal(80d, client.LastRequest!.StartSeconds);
        Assert.Equal(2, client.SourceRequests.Count);
        provider.FailNextWindow = true;
        await vm.SeekAsync(130);
        Assert.Equal(2, client.Calls);
        await vm.SeekAsync(130);
        await WaitForCursorStateAsync(() => client.Calls >= 3);
        Assert.Equal(110d, client.LastRequest.StartSeconds);
        Assert.Equal(3, client.SourceRequests.Count);
    }
}
