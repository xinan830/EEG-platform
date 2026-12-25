using System.Runtime.ExceptionServices;
using System.Windows;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using BrainPlatform.Desktop.Modules.Review.Waveform;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    private sealed class FakeLinkHighlightClient : IAlgorithmClient, IConnectivityClient, IMicrostatesClient
    {
        private readonly FakeConnectivityAlgorithmClient connectivity = new();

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
            string recordingId, ConnectivityWindowRequest request, CancellationToken cancellationToken = default) =>
            connectivity.ComputeConnectivityWindowAsync(recordingId, request, cancellationToken);

        public Task<MicrostatesAnalyzeResponse> ComputeMicrostatesAsync(
            string recordingId, MicrostatesAnalyzeRequest request, CancellationToken cancellationToken = default) =>
            Task.FromResult(BuildSampleMicrostatesResponse(recordingId, request));
    }

    private static async Task<RecordingReviewViewModel> CreateWaveformHighlightHarnessAsync()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["F3"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("F3-REF", "F3-REF", "F3", "V", true, null)], profile.Id);
        var client = new FakeLinkHighlightClient();
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "wf-link.edf", ".edf", "sha", 200.0, 120.0,
            ["F3", "O1", "O2", "Fz"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 120);
        var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/waveform-link-highlight",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        return vm;
    }

    [Fact]
    public async Task LinkDialogConfirm_WithEditedRange_KeepsCursorFixedAndSetsWaveformHighlight()
    {
        await using var vm = await CreateWaveformHighlightHarnessAsync();

        await vm.SeekAsync(21.0);
        await vm.OpenAnalysisAsync(RecordingReviewViewModel.ConnectivityPanelId);
        await vm.OpenAnalysisAsync(RecordingReviewViewModel.MicrostatesPanelId);

        Assert.Null(vm.ActiveLinkedWindowHighlight);

        var dialog = new AnalysisLinkDialogViewModel(vm, RecordingReviewViewModel.ConnectivityPanelId)
        {
            LinkTime = true,
            LinkBand = false,
            LinkChannel = false,
            FollowSource = false,
            StartSecondsText = "30",
            EndSecondsText = "80",
        };
        foreach (var target in dialog.Targets)
            target.IsSelected = target.TargetPanelId == RecordingReviewViewModel.MicrostatesPanelId;

        await dialog.ApplySelectedAsync();

        Assert.Empty(dialog.OverrideError);
        Assert.Equal(21.0, vm.PositionSeconds, 3);
        Assert.NotNull(vm.ActiveLinkedWindowHighlight);
        Assert.Equal(30.0, vm.ActiveLinkedWindowHighlight!.StartSeconds, 3);
        Assert.Equal(80.0, vm.ActiveLinkedWindowHighlight.EndSeconds, 3);
        Assert.False(vm.ActiveLinkedWindowHighlight.IsFollowingCursor);
        Assert.Contains("30.0–80.0 s", vm.ActiveLinkedWindowHighlight.Label);
    }

    [Fact]
    public async Task FollowSource_UpdatesWaveformHighlight_WhenCursorMoves()
    {
        await using var vm = await CreateWaveformHighlightHarnessAsync();

        await vm.SeekAsync(30.0);
        await vm.OpenAnalysisAsync(RecordingReviewViewModel.ConnectivityPanelId);
        await vm.OpenAnalysisAsync(RecordingReviewViewModel.MicrostatesPanelId);

        var snap1 = vm.CaptureLinkSnapshot(
            RecordingReviewViewModel.ConnectivityPanelId,
            new ReviewLinkedWindow(15.0, 45.0, null, null, 200.0, "test"));
        var preview1 = ReviewLinkCapabilities.EvaluateTarget(
            RecordingReviewViewModel.MicrostatesPanelId,
            snap1,
            vm.BuildTargetRuntimeInfo(RecordingReviewViewModel.MicrostatesPanelId),
            LinkFieldScope.TimeWindow);
        await vm.ApplyLinkBatchAsync(snap1, [preview1], LinkApplyMode.FollowSource, LinkFieldScope.TimeWindow);

        Assert.NotNull(vm.ActiveLinkedWindowHighlight);
        Assert.True(vm.ActiveLinkedWindowHighlight!.IsFollowingCursor);
        Assert.Equal(15.0, vm.ActiveLinkedWindowHighlight.StartSeconds, 3);
        Assert.Equal(45.0, vm.ActiveLinkedWindowHighlight.EndSeconds, 3);

        // Move cursor and recompute source connectivity window -> follower + waveform highlight follow
        await vm.SeekAsync(65.0);
        await vm.RefreshConnectivitySlotAsync(vm.GetOpenSlot(RecordingReviewViewModel.ConnectivityPanelId)!, forceRefresh: true);
        await vm.NotifyLinkSourceChangedAsync(RecordingReviewViewModel.ConnectivityPanelId);

        Assert.NotNull(vm.ActiveLinkedWindowHighlight);
        Assert.True(vm.ActiveLinkedWindowHighlight!.IsFollowingCursor);
        Assert.Equal(35.0, vm.ActiveLinkedWindowHighlight.StartSeconds, 3);
        Assert.Equal(65.0, vm.ActiveLinkedWindowHighlight.EndSeconds, 3);
        Assert.Contains("联动跟随", vm.ActiveLinkedWindowHighlight.Label);
    }

    [Fact]
    public async Task UnlinkTime_AndCloseTarget_ClearWaveformHighlight()
    {
        await using var vm = await CreateWaveformHighlightHarnessAsync();

        await vm.SeekAsync(30.0);
        await vm.OpenAnalysisAsync(RecordingReviewViewModel.ConnectivityPanelId);
        await vm.OpenAnalysisAsync(RecordingReviewViewModel.MicrostatesPanelId);

        var snap = vm.CaptureLinkSnapshot(
            RecordingReviewViewModel.ConnectivityPanelId,
            new ReviewLinkedWindow(30.0, 80.0, null, null, 200.0, "test"));
        var preview = ReviewLinkCapabilities.EvaluateTarget(
            RecordingReviewViewModel.MicrostatesPanelId,
            snap,
            vm.BuildTargetRuntimeInfo(RecordingReviewViewModel.MicrostatesPanelId),
            LinkFieldScope.TimeWindow);
        await vm.ApplyLinkBatchAsync(snap, [preview], LinkApplyMode.ApplyOnce, LinkFieldScope.None);
        Assert.NotNull(vm.ActiveLinkedWindowHighlight);

        await vm.UnlinkTargetFieldAsync(RecordingReviewViewModel.MicrostatesPanelId, LinkFieldScope.TimeWindow);
        Assert.Null(vm.ActiveLinkedWindowHighlight);

        // Re-apply and close target panel -> highlight clears as well
        await vm.ApplyLinkBatchAsync(snap, [preview], LinkApplyMode.ApplyOnce, LinkFieldScope.None);
        Assert.NotNull(vm.ActiveLinkedWindowHighlight);

        await vm.CloseAnalysisAsync(RecordingReviewViewModel.MicrostatesPanelId);
        Assert.Null(vm.ActiveLinkedWindowHighlight);
    }

    [Fact]
    public void ReviewTimelineNavigator_AcceptsLinkedWindowHighlightOnSta()
    {
        Exception? failure = null;
        var thread = new Thread(() =>
        {
            try
            {
                var navigator = new ReviewTimelineNavigator
                {
                    DurationSeconds = 120.0,
                    PositionSeconds = 30.0,
                    VisibleDurationSeconds = 10.0,
                    LinkedWindowHighlight = new ReviewWaveformLinkHighlight(
                        30.0, 80.0, "联动区间 30.0–80.0 s (50.0s)", "tip", false),
                };
                navigator.Measure(new Size(600, 26));
                navigator.Arrange(new Rect(0, 0, 600, 26));
                navigator.UpdateLayout();
                Assert.Equal(30.0, navigator.LinkedWindowHighlight.StartSeconds);
                Assert.Equal(80.0, navigator.LinkedWindowHighlight.EndSeconds);
            }
            catch (Exception ex)
            {
                failure = ex;
            }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        if (failure is not null) ExceptionDispatchInfo.Capture(failure).Throw();
    }
}
