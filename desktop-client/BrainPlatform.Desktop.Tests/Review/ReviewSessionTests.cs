using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public async Task Session_refresh_replaces_inputs_before_reenabling_export(bool follow)
    {
        var client = new RbpLinkClient();
        var provider = new PanelProvider("rbp");
        await using var vm = CursorReview(client, provider: provider);
        await vm.InitializeAsync();
        string[] ids = ["rbp", "connectivity"];
        await vm.ApplySessionAsync(30, 80, follow, ids, "alpha");
        Assert.True(vm.CanExportSynchronizedBatch(ids));
        var cursor = vm.PositionSeconds;
        vm.Preprocessing.ArtifactPolicy = "reject";
        vm.Preprocessing.PeakToPeakUv = 120;
        Assert.False(vm.CanExportSynchronizedBatch(ids));
        await WaitForCursorStateAsync(() => vm.CanExportSynchronizedBatch(ids));
        Assert.Equal(2, client.Calls);
        Assert.Equal(2, provider.Loads);
        Assert.Equal(cursor, vm.PositionSeconds);
        Assert.Equal((30d, 80d), vm.RbpAnalysis.DisplayedWindowRange);
        var snap = vm.SessionSnapshot(30, 80, "alpha");
        Assert.Equal(snap.InputDigest, vm.Session!.InputKey);
        Assert.Equal(snap.PreprocessingIdentity, System.Text.Json.JsonSerializer.Serialize(client.LastRequest!.Preprocessing));
        var policy = provider.Configurations.Last().GetProperty("preprocessing").GetProperty("artifact_rejection");
        Assert.Equal("reject", policy.GetProperty("policy").GetString());
        Assert.Equal(120, policy.GetProperty("peak_to_peak_uv").GetDouble());
    }

    [Fact]
    public async Task Session_new_window_supersedes_slow_input_refresh_without_mixing_results()
    {
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        string[] ids = ["connectivity", "source_localization"];
        await vm.ApplySessionAsync(30, 80, true, ids, "alpha");
        Assert.True(vm.CanExportSynchronizedBatch(ids));
        var slow = client.SlowSolve = new(TaskCreationOptions.RunContinuationsAsynchronously);
        try
        {
            vm.Preprocessing.ArtifactPolicy = "reject";
            await WaitForCursorStateAsync(() => client.SourceRequests.Count == 2 && client.Calls == 2);
            Assert.False(vm.CanExportSynchronizedBatch(ids));
            client.SlowSolve = null;
            await vm.SeekAsync(81);
            await WaitForCursorStateAsync(() => vm.CanExportSynchronizedBatch(ids));
            Assert.True(client.SourceTokens[1].IsCancellationRequested);
            Assert.Equal(31, client.SourceRequests.Last().StartSeconds);
            Assert.Equal(31, client.LastRequest!.StartSeconds);
            Assert.Equal(vm.SessionSnapshot(31, 81, "alpha").InputDigest, vm.Session!.InputKey);
        }
        finally { slow.TrySetCanceled(); }
    }

    [Theory]
    [InlineData("beta", false)]
    [InlineData("beta", true)]
    [InlineData("alpha", false)]
    public async Task Session_retains_independent_band_on_restore_and_navigation(string band, bool legacy)
    {
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        string[] ids = ["rbp", "connectivity"];
        await vm.ApplySessionAsync(30, 80, true, ids, "alpha");
        if (band == "alpha") await vm.UnlinkTargetFieldAsync("connectivity", LinkFieldScope.FrequencyBand);
        else
        {
            vm.ConnectivityAnalysis.SelectedBand = band;
            Assert.False(vm.CanExportSynchronizedBatch(ids));
            await WaitForCursorStateAsync(() => client.LastRequest?.Band == band && vm.HasAcceptedLinkSource("connectivity"));
        }
        Assert.True(vm.CanExportSynchronizedBatch(ids));
        await vm.ApplySessionAsync(31, 81, true, ids, "alpha");
        var path = System.IO.Path.GetTempFileName();
        try
        {
            var store = new SyncWorkbenchLayoutStore(path);
            Assert.True(vm.SaveCurrentSyncLayout("session", store).Saved);
            var layout = store.Load().Layout!;
            Assert.True(layout.Panels.Single(p => p.PanelId == "connectivity").SessionIndependentBand);
            if (legacy) Assert.True(store.Save(layout with
            {
                Panels = layout.Panels.Select(p => p with { SessionIndependentBand = null }).ToArray()
            }).Saved);
            await vm.CloseAnalysisAsync();
            vm.ConnectivityAnalysis.SelectedBand = "theta";
            await vm.RestoreSavedSyncLayoutAsync(store);
            Assert.Null(vm.SyncLayoutWarning);
            Assert.Equal(band, client.LastRequest!.Band);
            Assert.Null(vm.LinkCoordinator.GetTargetState("connectivity")!.LockedBand);
            Assert.Equal("alpha", vm.RbpAnalysis.SelectedTopomapBandId);
            await vm.SeekAsync(82);
            await WaitForCursorStateAsync(() => client.LastRequest?.StartSeconds == 32);
            Assert.Equal(band, client.LastRequest!.Band);
            await vm.ApplySessionAsync(32, 82, true, ids, "theta");
            Assert.Equal("theta", client.LastRequest!.Band);
        }
        finally { System.IO.File.Delete(path); }
    }

    [Theory]
    [InlineData("2-40", 2, 40)]
    [InlineData("3-30", 3, 30)]
    [InlineData("2-45", 2, 45)]
    public async Task Session_specparam_preview_matches_solver_and_restored_fit(string id, int low, int high)
    {
        var client = new FakeSpecparamAlgorithmClient();
        var profile = Profile("采集导联", Configuration());
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("O1", "O1", "O1", "V", true, null), new("F3", "F3", "F3", "V", true, null)], profile.Id);
        await using var vm = CursorReview(client, registeredMontage: montage);
        await vm.InitializeAsync();
        vm.SpecparamAnalysis.SelectedFreqRangeId = id;
        foreach (var band in new string?[] { null, "alpha" })
        {
            var preview = Assert.Single(vm.SessionPreview(vm.SessionSnapshot(30, 80, band), ["specparam"]));
            Assert.Contains($"{low}–{high} Hz", preview.SummaryLine);
            Assert.Null(preview.EffectiveBand);
        }
        await vm.ApplySessionAsync(30, 80, true, ["specparam"], "alpha");
        Assert.Equal(low, client.LastRequest!.FreqMinHz);
        Assert.Equal(high, client.LastRequest!.FreqMaxHz);
        var path = System.IO.Path.GetTempFileName();
        try
        {
            var store = new SyncWorkbenchLayoutStore(path);
            Assert.True(vm.SaveCurrentSyncLayout("fit", store).Saved);
            await vm.CloseAnalysisAsync();
            vm.SpecparamAnalysis.SelectedFreqRangeId = "2-40";
            await vm.RestoreSavedSyncLayoutAsync(store);
            Assert.Null(vm.SyncLayoutWarning);
            Assert.Equal(id, vm.SpecparamAnalysis.SelectedFreqRangeId);
            Assert.Equal(low, client.LastRequest!.FreqMinHz);
            Assert.Equal(high, client.LastRequest!.FreqMaxHz);
        }
        finally { System.IO.File.Delete(path); }
    }

    [Fact]
    public void Narrow_editor_previews_reverse_selection_without_committing()
    {
        Exception? failure = null;
        var thread = new Thread(() =>
        {
            try
            {
                var client = new RbpLinkClient();
                var vm = CursorReview(client);
                vm.InitializeAsync().GetAwaiter().GetResult();
                try
                {
                    var opened = false;
                    vm.SessionRangeRequested += (start, end) =>
                    {
                        var editor = new BrainPlatform.Desktop.Modules.Review.Views.ReviewSessionEditor(
                            vm, "connectivity", start, end) { Width = 420, Height = 360, ShowInTaskbar = false };
                        try
                        {
                            editor.Show();
                            editor.UpdateLayout();
                            Assert.Equal("30", editor.Start.Text);
                            Assert.Equal("80", editor.Stop.Text);
                            Assert.True(editor.Confirm.IsEnabled, editor.Error.Text);
                            editor.Span.Text = "20";
                            Assert.Equal("60", editor.Start.Text);
                            Assert.True(editor.Confirm.IsVisible);
                            Assert.InRange(editor.Confirm.TranslatePoint(new System.Windows.Point(), editor).X +
                                editor.Confirm.ActualWidth, 0, editor.ActualWidth);
                            Assert.Equal(2, editor.Choices.Columns);
                            editor.Clear.RaiseEvent(new System.Windows.RoutedEventArgs(System.Windows.Controls.Button.ClickEvent));
                            Assert.False(editor.Confirm.IsEnabled);
                            Assert.Empty(editor.Error.Text);
                            Assert.False(editor.Details.IsVisible);
                            editor.Width = 688;
                            editor.Height = 592;
                            editor.Start.Text = "30";
                            editor.UpdateLayout();
                            Assert.Equal(3, editor.Choices.Columns);
                            editor.Follow.IsChecked = true;
                            editor.Band.SelectedIndex = 3;
                            Assert.Equal("alpha", editor.Band.SelectedValue);
                            Assert.False(editor.FixedMode.IsChecked);
                            editor.SelectAll.RaiseEvent(new System.Windows.RoutedEventArgs(System.Windows.Controls.Button.ClickEvent));
                            Assert.True(editor.Details.IsVisible);
                            Assert.True(editor.Confirm.IsEnabled);
                            Assert.All(editor.Choices.Children.Cast<System.Windows.Controls.CheckBox>(), box => Assert.True(box.IsChecked));
                            editor.Details.RaiseEvent(new System.Windows.RoutedEventArgs(System.Windows.Controls.Button.ClickEvent));
                            editor.UpdateLayout();
                            Assert.True(editor.DetailPanel.IsVisible);
                            Assert.NotEmpty(editor.Preview.Text);
                            editor.Span.Text = "0";
                            Assert.False(editor.Confirm.IsEnabled);
                            Assert.False(editor.DetailPanel.IsVisible);
                            Assert.NotEmpty(editor.Error.Text);
                            opened = true;
                        }
                        finally { editor.Close(); }
                    };
                    vm.SelectSessionRange(80, 30);
                    Assert.True(opened);
                    Assert.False(vm.HasSession);
                    Assert.Equal(0, client.Calls);
                }
                finally { vm.DisposeAsync().AsTask().GetAwaiter().GetResult(); }
            }
            catch (Exception error) { failure = error; }
        }) { IsBackground = true };
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        Assert.True(thread.Join(TimeSpan.FromSeconds(15)));
        Assert.Null(failure);
    }

    private sealed class SixPanelClient : RbpLinkClient, IMicrostatesClient, ISpecparamClient
    {
        private readonly FakeMicrostatesAlgorithmClient micro = new();
        private readonly FakeSpecparamAlgorithmClient spectrum = new();
        public Task<MicrostatesAnalyzeResponse> ComputeMicrostatesAsync(string id, MicrostatesAnalyzeRequest request,
            CancellationToken token = default) => micro.ComputeMicrostatesAsync(id, request, token);
        public Task<SpecparamAnalyzeResponse> ComputeSpecparamAsync(string id, SpecparamAnalyzeRequest request,
            CancellationToken token = default) => spectrum.ComputeSpecparamAsync(id, request, token);
    }

    [Fact]
    public async Task Session_returns_to_original_window_and_retries_only_failed_spectrum()
    {
        var provider = new PanelProvider("rbp");
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client, provider: provider);
        await vm.InitializeAsync();
        string[] ids = ["rbp", "connectivity"];
        await vm.ApplySessionAsync(30, 80, true, ids, null);
        await vm.ApplySessionAsync(100, 150, true, ids, null);
        provider.FailNextWindow = true;
        await vm.ApplySessionAsync(30, 80, true, ids, null);
        Assert.False(vm.CanExportSynchronizedBatch(ids));
        Assert.Equal(30, client.LastRequest!.StartSeconds);
        var calls = client.Calls;
        await vm.ApplySessionAsync(30, 80, true, ids, null);
        Assert.Equal(calls, client.Calls);
        Assert.True(vm.CanExportSynchronizedBatch(ids), vm.SessionNotice);
    }

    [Fact]
    public async Task Session_six_panels_keep_instances_and_order_on_edit()
    {
        var client = new SixPanelClient();
        await using var vm = CursorReview(client, "psd", second: new PanelProvider("rbp"));
        await vm.InitializeAsync();
        string[] ids = ["psd", "rbp", "connectivity", "source_localization", "microstates", "specparam"];
        await vm.ApplySessionAsync(30, 80, false, ids, null);
        var slots = vm.OpenAnalysisSlots.ToArray();
        Assert.Equal(6, slots.Length);
        await vm.ApplySessionAsync(100, 150, false, ids, null);
        Assert.Equal(slots, vm.OpenAnalysisSlots.ToArray());
        foreach (var slot in slots)
        {
            Assert.False(slot.DispatchFailed, slot.DispatchNotice);
            var w = vm.CaptureLinkSnapshot(slot.AlgorithmId).Window;
            Assert.Equal((100d, 150d), (w.StartSeconds, w.EndSeconds));
        }
    }

    [Fact]
    public async Task Session_layout_restores_members_without_a_source()
    {
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        await vm.ApplySessionAsync(30, 80, true, ["rbp", "connectivity"], "alpha");
        var path = System.IO.Path.GetTempFileName();
        try
        {
            var store = new BrainPlatform.Desktop.Modules.Review.Analysis.Linking.SyncWorkbenchLayoutStore(path);
            var original = BrainPlatform.Desktop.Modules.Review.Analysis.Linking.SyncWorkbenchLayout.CreateDefaultFourPanelPreset();
            Assert.True(store.Save(original).Saved);
            var bytes = System.IO.File.ReadAllBytes(path);
            Assert.True(vm.SaveCurrentSyncLayout("session", store).Saved);
            Assert.Equal(bytes, System.IO.File.ReadAllBytes(path + ".legacy"));
            await vm.CloseAnalysisAsync();
            Assert.False(vm.HasSession);
            await vm.SeekAsync(120);
            await vm.RestoreSavedSyncLayoutAsync(store);
            Assert.Null(vm.SyncLayoutWarning);
            Assert.True(vm.Session!.Follow);
            Assert.Equal(70, vm.Session.Window.StartSeconds);
            Assert.Equal(70, client.LastRequest!.StartSeconds);
            Assert.Equal((70d, 120d), vm.RbpAnalysis.DisplayedWindowRange);
            System.IO.File.Copy(path + ".legacy", path, overwrite: true);
            var restored = store.Load();
            Assert.False(restored.FallbackToIndependentPanels);
            Assert.Equal(original.LayoutId, restored.Layout!.LayoutId);
            Assert.Null(restored.Layout.SessionFollow);
            Assert.Equal(original.Panels.ToArray(), restored.Layout.Panels.ToArray());
        }
        finally
        {
            System.IO.File.Delete(path);
            System.IO.File.Delete(path + ".legacy");
        }
    }

    [Fact]
    public async Task Session_accepts_lazy_registration_and_reuses_unchanged_members()
    {
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client, lazyRegistration: true);
        await vm.InitializeAsync();
        await vm.ApplySessionAsync(30, 80, true, ["connectivity"], null);
        await vm.ApplySessionAsync(30, 80, true, ["connectivity", "source_localization"], null);
        Assert.Equal(1, client.Calls);
        Assert.Single(client.SourceRequests);
        await Assert.ThrowsAsync<InvalidOperationException>(() =>
            vm.ApplySessionAsync(80, 30, true, ["connectivity"], null));
        Assert.Equal(2, vm.Session!.Members.Count);
        Assert.Equal(80, vm.PositionSeconds);
    }

    [Fact]
    public async Task Session_slow_member_does_not_block_new_window()
    {
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        string[] members = ["source_localization", "connectivity"];
        var gate = client.SlowSolve = new(TaskCreationOptions.RunContinuationsAsynchronously);
        var first = vm.ApplySessionAsync(30, 80, true, members, null);
        try
        {
            await WaitForCursorStateAsync(() => client.Calls == 1 && client.SourceRequests.Count == 1);
            client.SlowSolve = null;
            await vm.ApplySessionAsync(100, 150, true, members, null).WaitAsync(TimeSpan.FromSeconds(5));
            Assert.Equal(100, client.LastRequest!.StartSeconds);
            Assert.Equal(100, client.SourceRequests.Last().StartSeconds);
        }
        finally { gate.TrySetCanceled(); await first; }
        Assert.Equal(150, vm.PositionSeconds);
        Assert.Equal(100, vm.ActiveLinkedWindowHighlight!.StartSeconds);
    }

    [Fact]
    public async Task Session_replaces_range_without_reopening_or_waiting_for_a_source()
    {
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        await vm.SeekAsync(21);
        string[] members = ["connectivity", "source_localization"];
        await vm.ApplySessionAsync(30, 80, false, members, null);
        Assert.Equal(21, vm.PositionSeconds);
        var connection = vm.GetOpenSlot("connectivity");
        Assert.NotNull(connection);
        Assert.Equal(30, client.LastRequest!.StartSeconds);
        Assert.Equal(80, Assert.Single(client.SourceRequests).EndSeconds);
        vm.FocusAnalysisSlot("connectivity");
        var frozen = vm.CaptureFrozenComparisonSide("A");
        await vm.ApplySessionAsync(100, 150, true, members, null);
        Assert.Same(connection, vm.GetOpenSlot("connectivity"));
        Assert.Equal(30, frozen.StartSeconds);
        Assert.Equal(150, vm.PositionSeconds);
        Assert.Equal(2, client.Calls);
        await vm.CloseAnalysisAsync("source_localization");
        await vm.SeekAsync(151);
        await WaitForCursorStateAsync(() => client.LastRequest?.StartSeconds == 101);
        Assert.Equal(2, client.SourceRequests.Count);
        await vm.EndSessionAsync();
        Assert.Null(vm.Session);
        Assert.True(vm.ConnectivityAnalysis.HasData);
        Assert.Same(connection, vm.GetOpenSlot("connectivity"));
    }
}
