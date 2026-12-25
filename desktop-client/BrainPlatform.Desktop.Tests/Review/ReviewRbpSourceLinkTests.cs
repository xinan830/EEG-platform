using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    private class RbpLinkClient : FakeConnectivityAlgorithmClient, ISourceLocalizationClient
    {
        public List<SourceLocalizationRequest> SourceRequests { get; } = [];
        public List<CancellationToken> SourceTokens { get; } = [];
        public TaskCompletionSource<SourceLocalizationResponse>? SlowSolve { get; set; }
        public Task<SourceLocalizationGateResponse> GetSourceLocalizationStatusAsync(
            bool forceRefresh = false, CancellationToken cancellationToken = default) =>
            Task.FromResult(new SourceLocalizationGateResponse("template-source-gate-v5", true, true, true,
                true, true, "SOURCE_MODEL_READY", "ok", "test", "fsaverage-ico5-bem3-sloreta-v1",
                "v1", "source_model", [], false, "sha-manifest"));

        public Task<SourceLocalizationResponse> AnalyzeSourceLocalizationAsync(
            string recordingId, SourceLocalizationRequest request, CancellationToken cancellationToken = default)
        {
            SourceRequests.Add(request);
            SourceTokens.Add(cancellationToken);
            if (SlowSolve is { } slow) return slow.Task.WaitAsync(cancellationToken);
            var response = BuildSampleSourceLocalizationResponse(recordingId, request.SelectedReference);
            return Task.FromResult(response with
            {
                StartSeconds = request.StartSeconds, EndSeconds = request.EndSeconds,
                Provenance = response.Provenance! with
                {
                    SelectedMontageId = request.MontageId, FrequencyBandId = request.FrequencyBand,
                    LowHz = request.LowHz, HighHz = request.HighHz,
                    RequestedStartSeconds = request.StartSeconds, RequestedEndSeconds = request.EndSeconds,
                    EffectiveStartSeconds = request.StartSeconds, EffectiveEndSeconds = request.EndSeconds
                }
            });
        }
    }

    private sealed class MappedRbpProvider() : PanelProvider("rbp"), IReviewTopomapProvider
    {
        public TaskCompletionSource<TopomapResponse> Pending { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public bool IgnoreTopomapCancellation { get; set; }
        public double? PendingWindowStartSeconds { get; set; }
        public double? PendingWindowEndSeconds { get; set; }
        public Task<TopomapResponse> LoadTopomapAsync(WindowPreviewResponse window,
            CancellationToken cancellationToken, IReadOnlyList<string> fieldIds) =>
            IsPendingWindow(window) ? IgnoreTopomapCancellation ? Pending.Task : Pending.Task.WaitAsync(cancellationToken) :
                Task.FromResult(Map(window.WindowStartSeconds!.Value, window.WindowEndSeconds!.Value));

        private bool IsPendingWindow(WindowPreviewResponse window) =>
            PendingWindowStartSeconds is { } start && PendingWindowEndSeconds is { } end
                ? window.WindowStartSeconds == start && window.WindowEndSeconds == end
                : window.WindowStartSeconds == 50 && window.WindowEndSeconds == 80;

        public static TopomapResponse Map(double start, double end) => new("id", "recording", start, end,
            "ready", "v1", "build", "montage", "surface", "m",
            [new("rbp.relative.alpha", "alpha", "ratio", null, [], null, "ready", [], [], null, null)], null, null);
    }

    private static AnalysisLinkDialogViewModel RbpDialog(RecordingReviewViewModel vm)
    {
        var dialog = new AnalysisLinkDialogViewModel(vm, "rbp") { EndSecondsText = "80", StartSecondsText = "50" };
        foreach (var target in dialog.Targets)
            target.IsSelected = target.TargetPanelId is "source_localization" or "connectivity";
        Assert.Equal(2, dialog.SelectedApplicableCount);
        return dialog;
    }

    [Theory]
    [InlineData(80)]
    [InlineData(90)]
    public async Task Locked_rbp_links_both_targets_and_freezes_the_correct_window_before_its_end(int end)
    {
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        await vm.SeekAsync(52);
        await vm.OpenAnalysisAsync("rbp");
        var dialog = RbpDialog(vm);
        dialog.EndSecondsText = end.ToString();
        await dialog.ApplySelectedAsync();
        Assert.True(dialog.OverrideError.Length == 0, DescribeRbp(vm, dialog));
        Assert.Equal(1, client.Calls);
        Assert.Equal(50d, client.LastRequest!.StartSeconds);
        Assert.Equal(end - 50d, client.LastRequest.WindowSeconds);
        Assert.True(vm.SourceLocalizationAnalysis.CanExport, vm.SourceLocalizationAnalysis.GateReasonText);
        var source = Assert.Single(client.SourceRequests);
        Assert.Equal((50d, (double)end), (source.StartSeconds, source.EndSeconds));
        vm.FocusAnalysisSlot("rbp");
        await vm.SeekAsync(110);
        var frozen = vm.CaptureFrozenComparisonSide("A");
        Assert.Equal((50d, (double)end), (frozen.StartSeconds, frozen.EndSeconds));
        await vm.UnlinkTargetAsync("rbp");
        Assert.False(vm.RbpAnalysis.IsWindowLocked);
        Assert.Equal(110d, vm.GetOpenSlot("rbp")!.CurrentWindow!.WindowEndSeconds);
        Assert.Equal((105d, 110d), vm.RbpAnalysis.DisplayedWindowRange);
    }

    [Fact]
    public async Task Short_spectral_source_is_blocked_in_preview_before_any_solver_runs()
    {
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client);
        await vm.InitializeAsync();
        await vm.SeekAsync(32);
        await vm.OpenAnalysisAsync("rbp");
        var before = vm.GetOpenSlot("rbp")!.ActiveRunRequest;
        var dialog = RbpDialog(vm);
        dialog.EndSecondsText = "53.998";
        Assert.Contains("RBP", dialog.OverrideError);
        Assert.Contains("4 s", dialog.OverrideError);
        await dialog.ApplySelectedAsync();
        Assert.Same(before, vm.GetOpenSlot("rbp")!.ActiveRunRequest);
        Assert.Empty(client.SourceRequests);
        Assert.Equal(0, client.Calls);
    }

    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task Locked_rbp_retries_failed_source_without_editing_the_window(bool reopen)
    {
        var provider = new PanelProvider("rbp");
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client, provider: provider);
        await vm.InitializeAsync();
        await vm.SeekAsync(52);
        await vm.OpenAnalysisAsync("rbp");
        var dialog = RbpDialog(vm);
        provider.FailNextWindow = true;
        await dialog.ApplySelectedAsync();
        Assert.NotEmpty(dialog.OverrideError);
        Assert.Empty(client.SourceRequests);
        Assert.Equal(0, client.Calls);
        var before = provider.Loads;
        if (reopen) dialog = RbpDialog(vm);
        await dialog.ApplySelectedAsync();
        Assert.Empty(dialog.OverrideError);
        Assert.Equal(before + 1, provider.Loads);
        Assert.Single(client.SourceRequests);
        Assert.Equal(1, client.Calls);
    }

    [Theory]
    [InlineData(50)]
    [InlineData(55)]
    public async Task Locked_rbp_waits_for_selected_topomap_and_rejects_a_different_range(int start)
    {
        var provider = new MappedRbpProvider();
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client, provider: provider);
        await vm.InitializeAsync();
        await vm.SeekAsync(52);
        await vm.OpenAnalysisAsync("rbp");
        vm.RbpAnalysis.SelectedChart = "脑电地形图";
        var dialog = RbpDialog(vm);
        var applying = dialog.ApplySelectedAsync();
        Assert.False(applying.IsCompleted, DescribeRbp(vm, dialog));
        Assert.Equal(0, client.Calls);
        provider.Pending.SetResult(MappedRbpProvider.Map(start, 80));
        await applying.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.Equal(start == 50, dialog.OverrideError.Length == 0);
        Assert.Equal(start == 50 ? 1 : 0, client.Calls);
        Assert.Equal(client.Calls, client.SourceRequests.Count);
    }

    private static string DescribeRbp(RecordingReviewViewModel vm, AnalysisLinkDialogViewModel dialog)
    {
        var slot = vm.GetOpenSlot("rbp")!;
        return $"{dialog.OverrideError} {slot.AnalysisStatusText} {vm.RbpAnalysis.StatusText} " +
            $"{vm.RbpAnalysis.LockedWindowText} {slot.CurrentWindow?.WindowStartSeconds}–{slot.CurrentWindow?.WindowEndSeconds} " +
            $"{slot.CurrentWindow?.Window?.StartSample}:{slot.CurrentWindow?.Window?.EndSample} " +
            $"{vm.LinkCoordinator.GetTargetState("rbp")?.LockedWindow}";
    }
}
