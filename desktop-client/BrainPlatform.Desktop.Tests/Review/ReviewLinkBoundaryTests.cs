using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using BrainPlatform.Desktop.Shared.Time;
using System.IO;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    [Fact]
    public void Cursor_recovers_exact_sample_without_promoting_earlier_times()
    {
        Assert.Equal(32001, RecordingTimeMapper.ToCursorSample(32.001, 1000, 90000));
        Assert.Equal(32000, RecordingTimeMapper.ToCursorSample(Math.BitDecrement(32.001), 1000, 90000));
    }

    [Theory]
    [InlineData("connectivity", "rbp", "delta", 10)]
    [InlineData("stft", "connectivity", "delta", 10)]
    [InlineData("stft", "connectivity", "alpha", 5)]
    public async Task Invalid_link_keeps_existing_result_and_does_not_lock_either_panel(
        string source, string target, string band, int span)
    {
        var client = new FakeConnectivityAlgorithmClient();
        var adapter = source == "stft" ? source : target;
        await using var vm = CursorReview(client, adapter, clock: () => 0);
        await vm.InitializeAsync();
        await vm.SeekAsync(60);
        await vm.OpenAnalysisAsync(adapter);
        await vm.OpenAnalysisAsync("connectivity");
        if (band == "delta")
        {
            vm.ConnectivityAnalysis.SelectedBand = band;
            await WaitForCursorStateAsync(() => client.Calls == 2 &&
                vm.GetOpenSlot("connectivity")!.HasComputedWindowRange);
        }
        var before = vm.GetOpenSlot(adapter)!.ActiveRunRequest;
        var dialog = new AnalysisLinkDialogViewModel(vm, source)
        {
            LinkBand = source == "stft", LinkChannel = false,
            StartSecondsText = "50", EndSecondsText = (50 + span).ToString()
        };
        foreach (var item in dialog.Targets) item.IsSelected = item.TargetPanelId == target;
        await dialog.ApplySelectedAsync();
        Assert.True(dialog.SelectedApplicableCount == 0 || dialog.OverrideError.Length > 0);
        Assert.True(vm.ConnectivityAnalysis.HasData);
        Assert.False(vm.HasLockedWindow(source));
        Assert.False(vm.HasLockedWindow(target));
        Assert.Same(before, vm.GetOpenSlot(adapter)!.ActiveRunRequest);
    }

    [Fact]
    public async Task Restore_preserves_source_time_lock_at_new_cursor()
    {
        await using var vm = CursorReview(new FakeConnectivityAlgorithmClient(), clock: () => 0);
        await vm.InitializeAsync();
        await vm.SeekAsync(60);
        await vm.OpenAnalysisAsync("connectivity");
        var snap = vm.CaptureLinkSnapshot("connectivity", new(50, 70, 25000, 35000, 500, "test"));
        await vm.ApplySourcePanelOverrideAsync(snap, LinkFieldScope.TimeWindow);
        Assert.True(vm.HasLockedWindow("connectivity"));
        var file = Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N") + ".json");
        try
        {
            var store = new SyncWorkbenchLayoutStore(file);
            Assert.True(vm.SaveCurrentSyncLayout("test", store).Saved);
            await vm.SeekAsync(120);
            await vm.RestoreSavedSyncLayoutAsync(store);
            var restored = vm.LinkCoordinator.GetTargetState("connectivity")?.LockedWindow;
            Assert.NotNull(restored);
            Assert.Equal(100, restored.StartSeconds);
            Assert.Equal(120, restored.EndSeconds);
            Assert.False(vm.GetOpenSlot("connectivity")!.IsFollowCursorEnabled);
        }
        finally { File.Delete(file); }
    }

    [Theory]
    [InlineData("idle")]
    [InlineData("play")]
    [InlineData("between-ticks")]
    [InlineData("other-source")]
    public async Task Follow_survives_pause_and_unrelated_one_off_apply(string action)
    {
        var client = new DelayedTargetClient();
        client.Release.TrySetResult();
        var clock = 0d;
        await using var vm = CursorReview(client, clock: () => clock);
        await vm.InitializeAsync();
        await vm.SeekAsync(60);
        await vm.OpenAnalysisAsync("rbp");
        await vm.OpenAnalysisAsync("connectivity");
        var snap = vm.CaptureLinkSnapshot("connectivity");
        var target = ReviewLinkCapabilities.EvaluateTarget("rbp", snap,
            vm.BuildTargetRuntimeInfo("rbp"), LinkFieldScope.TimeWindow);
        await vm.ApplyLinkBatchAsync(snap, [target], LinkApplyMode.FollowSource, LinkFieldScope.TimeWindow);
        if (action == "other-source")
        {
            var dialog = new AnalysisLinkDialogViewModel(vm, "rbp") { LinkBand = false, LinkChannel = false };
            foreach (var item in dialog.Targets) item.IsSelected = item.TargetPanelId == "dynamic_connectivity";
            Assert.Equal(1, dialog.SelectedApplicableCount);
            await dialog.ApplySelectedAsync();
            Assert.True(vm.HasLockedWindow("dynamic_connectivity"));
        }
        vm.FocusAnalysisSlot("connectivity");
        if (action is "play" or "between-ticks") vm.TogglePlayback();
        vm.ConnectivityAnalysis.SelectedWindowSeconds = 20;
        await WaitForCursorStateAsync(() => client.Calls == 2 &&
            vm.GetOpenSlot("connectivity")!.HasComputedWindowRange);
        if (action is "play" or "between-ticks")
        {
            if (action == "between-ticks") clock += 0.2;
            Assert.Equal(30, vm.LinkCoordinator.GetTargetState("rbp")!.LockedWindow!.DurationSeconds);
            vm.TogglePlayback();
        }
        await WaitForCursorStateAsync(() => vm.LinkCoordinator.GetTargetState("rbp")?.LockedWindow?.DurationSeconds == 20);
        Assert.Equal(40, vm.LinkCoordinator.GetTargetState("rbp")!.LockedWindow!.StartSeconds);
        Assert.Equal(2, client.Calls);
    }

    [Fact]
    public async Task Follow_cycle_is_rejected_before_changing_targets()
    {
        await using var vm = CursorReview(new FakeConnectivityAlgorithmClient());
        await vm.InitializeAsync();
        await vm.SeekAsync(60);
        await vm.OpenAnalysisAsync("rbp");
        await vm.OpenAnalysisAsync("connectivity");
        var snap = vm.CaptureLinkSnapshot("connectivity");
        var target = ReviewLinkCapabilities.EvaluateTarget("rbp", snap,
            vm.BuildTargetRuntimeInfo("rbp"), LinkFieldScope.TimeWindow);
        await vm.ApplyLinkBatchAsync(snap, [target], LinkApplyMode.FollowSource, LinkFieldScope.TimeWindow);
        var previous = vm.LinkCoordinator.GetTargetState("rbp");
        var dialog = new AnalysisLinkDialogViewModel(vm, "rbp")
        {
            LinkBand = false, LinkChannel = false, FollowSource = true
        };
        foreach (var item in dialog.Targets) item.IsSelected = item.TargetPanelId == "connectivity";
        await dialog.ApplySelectedAsync();
        Assert.Contains("循环", dialog.OverrideError);
        Assert.Same(previous, vm.LinkCoordinator.GetTargetState("rbp"));
        Assert.Null(vm.LinkCoordinator.GetTargetState("connectivity"));
    }

    [Fact]
    public async Task Linked_epoch_preview_explains_unused_tail_and_spectral_request()
    {
        await using var vm = CursorReview(new FakeConnectivityAlgorithmClient());
        await vm.InitializeAsync();
        await vm.OpenAnalysisAsync("connectivity");
        var snap = vm.CaptureLinkSnapshot("rbp", new(50, 61, 25000, 30500, 500, "test"));
        var preview = ReviewLinkCapabilities.EvaluateTarget("connectivity", snap,
            vm.BuildTargetRuntimeInfo("connectivity"), LinkFieldScope.TimeWindow);
        Assert.True(preview.CanApply);
        Assert.Contains("末尾", preview.SummaryLine);
        var spectral = ReviewLinkCapabilities.EvaluateTarget("psd", snap,
            vm.BuildTargetRuntimeInfo("psd"), LinkFieldScope.TimeWindow);
        Assert.DoesNotContain(spectral.Outcomes, o => o.ToString()!.Contains("不重跑"));
    }

    [Fact]
    public async Task Linked_epoch_valid_override_reaches_target_after_success()
    {
        await using var vm = CursorReview(new FakeConnectivityAlgorithmClient());
        await vm.InitializeAsync();
        await vm.SeekAsync(60);
        await vm.OpenAnalysisAsync("rbp");
        await vm.OpenAnalysisAsync("connectivity");
        var dialog = new AnalysisLinkDialogViewModel(vm, "connectivity")
        {
            LinkBand = false, LinkChannel = false, StartSecondsText = "50", EndSecondsText = "70"
        };
        foreach (var item in dialog.Targets) item.IsSelected = item.TargetPanelId == "rbp";
        await dialog.ApplySelectedAsync();
        Assert.Empty(dialog.OverrideError);
        Assert.Equal(20, vm.LinkCoordinator.GetTargetState("rbp")!.LockedWindow!.DurationSeconds);
        Assert.Equal(20, vm.CaptureLinkSnapshot("connectivity").Window.DurationSeconds);
    }

    [Fact]
    public void Follow_cycle_in_saved_layout_fails_closed_and_chains_restore_parent_first()
    {
        var layout = SyncWorkbenchLayout.CreateDefaultFourPanelPreset() with
        {
            Panels = [
                new("connectivity", "default", LinkFieldScope.TimeWindow, FollowSourcePanelId: "rbp"),
                new("rbp", "default", LinkFieldScope.TimeWindow, FollowSourcePanelId: "psd"),
                new("psd", "default", LinkFieldScope.None)]
        };
        Assert.True(layout.ValidateSafe().IsValid);
        Assert.Equal(["psd", "rbp", "connectivity"], layout.InDependencyOrder().Select(x => x.PanelId));
        var cycle = layout with
        {
            Panels = [layout.Panels[0], layout.Panels[1],
                new("psd", "default", LinkFieldScope.TimeWindow, FollowSourcePanelId: "connectivity")]
        };
        Assert.False(cycle.ValidateSafe().IsValid);
    }

    [Theory]
    [InlineData("rbp")]
    [InlineData("psd")]
    [InlineData("stft")]
    public async Task Linked_epoch_spectral_source_valid_override_reaches_connectivity(string panel)
    {
        await using var vm = CursorReview(new FakeConnectivityAlgorithmClient(), panel);
        await vm.InitializeAsync();
        await vm.SeekAsync(60);
        await vm.OpenAnalysisAsync(panel);
        var dialog = new AnalysisLinkDialogViewModel(vm, panel)
        {
            LinkBand = false, LinkChannel = false, StartSecondsText = "50", EndSecondsText = "70"
        };
        foreach (var item in dialog.Targets) item.IsSelected = item.TargetPanelId == "connectivity";
        await dialog.ApplySelectedAsync();
        Assert.Empty(dialog.OverrideError);
        Assert.Equal(20, vm.LinkCoordinator.GetTargetState("connectivity")!.LockedWindow!.DurationSeconds);
        Assert.Equal(20, vm.CaptureLinkSnapshot("connectivity").Window.DurationSeconds);
    }

    [Fact]
    public void Linked_epoch_grid_has_one_canonical_digest_input()
    {
        var requested = new ReviewLinkedWindow(32.0011, 52.0009, null, null, 1000, "manual");
        var grid = requested.OnSampleGrid();
        Assert.Equal(32001, grid.StartSample);
        Assert.Equal(52001, grid.EndSample);
        Assert.Equal(32.001, grid.StartSeconds);
        Assert.Equal(52.001, grid.EndSeconds);
        Assert.Equal(grid, grid.OnSampleGrid());
        Assert.False((requested with { EndSeconds = 32.0012 }).OnSampleGrid().IsValid);
    }

    [Fact]
    public async Task Four_panel_preset_applies_twenty_seconds_before_any_dependent_solve()
    {
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client, "psd", second: new MappedRbpProvider());
        await vm.InitializeAsync();
        await vm.SeekAsync(60);
        await vm.ApplyDefaultSyncWorkbenchAsync();
        Assert.Null(vm.SyncLayoutWarning);
        foreach (var id in new[] { "psd", "rbp", "source_localization", "connectivity" })
        {
            var window = vm.CaptureLinkSnapshot(id).Window;
            Assert.Equal(40, window.StartSeconds);
            Assert.Equal(60, window.EndSeconds);
        }
        Assert.Equal(40, Assert.Single(client.SourceRequests).StartSeconds);
        Assert.Equal(20, client.LastRequest!.WindowSeconds);
        Assert.Equal("alpha", client.LastRequest.Band);
        await vm.SeekAsync(110);
        await WaitForCursorStateAsync(() => client.LastRequest?.StartSeconds == 90 &&
            client.SourceRequests.Last().EndSeconds == 110);
    }

    [Fact]
    public async Task Missing_results_and_unsupported_fields_cannot_create_links()
    {
        await using var vm = CursorReview(new FakeConnectivityAlgorithmClient());
        await vm.InitializeAsync();
        Assert.False(vm.CaptureLinkSnapshot("psd").Window.IsValid);
        await vm.OpenAnalysisAsync("rbp");
        var snap = vm.CaptureLinkSnapshot("rbp");
        var info = vm.BuildTargetRuntimeInfo("connectivity");
        Assert.False(ReviewLinkCapabilities.EvaluateTarget("connectivity", snap, info, LinkFieldScope.FocusChannel).CanApply);
        Assert.True(ReviewPanelCursorPolicy.IsCursorOutsideResultRange(70.001, 50, 70));
        Assert.False(ReviewPanelCursorPolicy.IsCursorOutsideResultRange(70, 50, 70));
        Assert.False(ReviewPanelCursorPolicy.IsCursorOutsideResultRange(50, 50, 70));
        Assert.True(ReviewPanelCursorPolicy.IsCursorOutsideResultRange(49.999, 50, 70));
    }

    [Fact]
    public async Task Layout_round_trip_restores_focus_scope_cursor_and_custom_band()
    {
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client, "psd");
        await vm.InitializeAsync();
        await vm.SeekAsync(40);
        await vm.OpenAnalysisAsync("psd");
        vm.PsdAnalysis.SelectedView = "频谱";
        vm.PsdAnalysis.SelectedScope = PsdReviewAnalysisViewModel.ScopeWindow;
        vm.PsdAnalysis.SelectedChannel = "F3-REF";
        vm.PsdAnalysis.FilterSpectrum = true;
        vm.PsdAnalysis.CustomBand.Restore(7.5, 13);
        await vm.OpenAnalysisAsync("source_localization");
        var source = vm.GetOpenSlot("source_localization")!;
        vm.SourceLocalizationAnalysis.SelectedBandId = "custom";
        vm.SourceLocalizationAnalysis.CustomLowHzText = "8.25";
        vm.SourceLocalizationAnalysis.CustomHighHzText = "12.75";
        await vm.RefreshSourceLocalizationSlotAsync(source, forceRefresh: true);
        source.FollowCursor = true;
        var file = Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N") + ".json");
        try
        {
            var store = new SyncWorkbenchLayoutStore(file);
            Assert.True(vm.SaveCurrentSyncLayout("test", store).Saved);
            source.FollowCursor = false;
            vm.SourceLocalizationAnalysis.SelectedBandId = "beta";
            vm.PsdAnalysis.FilterSpectrum = false;
            vm.PsdAnalysis.CustomBand.Restore(1, 40);
            vm.PsdAnalysis.SelectedScope = PsdReviewAnalysisViewModel.ScopeSummary;
            vm.PsdAnalysis.SelectedChannel = null;
            await vm.RestoreSavedSyncLayoutAsync(store);
            Assert.Null(vm.SyncLayoutWarning);
            Assert.True(source.FollowCursor);
            Assert.Equal((7.5, 13d), vm.PsdAnalysis.SpectrumRange);
            Assert.Equal("F3-REF", vm.PsdAnalysis.SelectedChannel);
            Assert.Equal(PsdReviewAnalysisViewModel.ScopeWindow, vm.PsdAnalysis.SelectedScope);
            Assert.Equal("custom", client.SourceRequests.Last().FrequencyBand);
            Assert.Equal(8.25, client.SourceRequests.Last().LowHz);
            Assert.Equal(12.75, client.SourceRequests.Last().HighHz);
        }
        finally { File.Delete(file); }
    }

    private sealed class FailingLinkClient : FakeConnectivityAlgorithmClient, IConnectivityClient
    {
        public bool Fail { get; set; }
        Task<ConnectivityWindowResponse> IConnectivityClient.ComputeConnectivityWindowAsync(
            string recordingId, ConnectivityWindowRequest request, CancellationToken ct) =>
            Fail ? Task.FromException<ConnectivityWindowResponse>(new InvalidOperationException("test failure"))
                 : base.ComputeConnectivityWindowAsync(recordingId, request, ct);
    }

    [Fact]
    public async Task Target_failure_keeps_dialog_retryable_without_changing_the_source()
    {
        var client = new FailingLinkClient { Fail = true };
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        await vm.SeekAsync(60);
        await vm.OpenAnalysisAsync("rbp");
        var dialog = new AnalysisLinkDialogViewModel(vm, "rbp")
        {
            LinkBand = false, LinkChannel = false, StartSecondsText = "50", EndSecondsText = "70"
        };
        foreach (var item in dialog.Targets) item.IsSelected = item.TargetPanelId == "connectivity";
        await dialog.ApplySelectedAsync();
        Assert.Contains("connectivity", dialog.OverrideError);
        Assert.False(vm.ConnectivityAnalysis.HasData);
        client.Fail = false;
        await dialog.ApplySelectedAsync();
        Assert.Empty(dialog.OverrideError);
        Assert.True(vm.HasAcceptedLinkSource("connectivity"));
        Assert.Equal(50, client.LastRequest!.StartSeconds);
        Assert.Equal(20, client.LastRequest.WindowSeconds);
    }

    [Fact]
    public async Task Linked_epoch_runtime_source_failure_keeps_target_untouched()
    {
        var client = new FailingLinkClient();
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        await vm.SeekAsync(60);
        await vm.OpenAnalysisAsync("rbp");
        await vm.OpenAnalysisAsync("connectivity");
        Assert.True(vm.ConnectivityAnalysis.HasData);
        var prior = vm.GetOpenSlot("rbp")!.ActiveRunRequest;
        client.Fail = true;
        var dialog = new AnalysisLinkDialogViewModel(vm, "connectivity")
        {
            LinkBand = false, LinkChannel = false, StartSecondsText = "50", EndSecondsText = "70"
        };
        foreach (var item in dialog.Targets) item.IsSelected = item.TargetPanelId == "rbp";
        await dialog.ApplySelectedAsync();
        Assert.NotEmpty(dialog.OverrideError);
        Assert.False(vm.HasLockedWindow("rbp"));
        Assert.Same(prior, vm.GetOpenSlot("rbp")!.ActiveRunRequest);
        Assert.Throws<InvalidOperationException>(() => vm.CaptureFrozenComparisonSide("A"));
    }
}
