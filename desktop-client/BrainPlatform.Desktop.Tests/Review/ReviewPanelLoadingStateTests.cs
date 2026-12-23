using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    private sealed class DeferredMicrostatesAlgorithmClient : IAlgorithmClient, IMicrostatesClient
    {
        public TaskCompletionSource<MicrostatesAnalyzeResponse> Pending { get; set; } =
            new(TaskCreationOptions.RunContinuationsAsynchronously);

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

        public async Task<MicrostatesAnalyzeResponse> ComputeMicrostatesAsync(
            string recordingId,
            MicrostatesAnalyzeRequest request,
            CancellationToken cancellationToken = default)
        {
            await using var _ = cancellationToken.Register(() => Pending.TrySetCanceled(cancellationToken));
            return await Pending.Task;
        }
    }

    private static (RecordingReviewViewModel ViewModel, DeferredMicrostatesAlgorithmClient Client) CreateMicrostatesLoadingHarness()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["F3"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("F3-REF", "F3-REF", "F3", "V", true, null)], profile.Id);
        var client = new DeferredMicrostatesAlgorithmClient();
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "ms-loading.edf", ".edf", "sha", 200.0, 100.0,
            ["Fp1", "Fp2", "F3", "F4", "C3", "C4", "O1", "O2"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 100);
        var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/microstates-loading-fixture",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        return (vm, client);
    }

    [Fact]
    public async Task CardLoadingScope_IsReferenceCountedIdempotentAndClearable()
    {
        var (vm, _) = CreateMicrostatesLoadingHarness();
        await using var ownedVm = vm;
        var slot = vm.CreateStandaloneSlot(RecordingReviewViewModel.MicrostatesPanelId);

        Assert.False(slot.IsPanelLoading);
        Assert.Equal(string.Empty, slot.LoadingMessage);

        var first = slot.BeginLoading("第一步");
        Assert.True(slot.IsPanelLoading);
        Assert.Equal("第一步", slot.LoadingMessage);

        var second = slot.BeginLoading("第二步");
        Assert.True(slot.IsPanelLoading);
        Assert.Equal("第二步", slot.LoadingMessage);

        first.Dispose();
        first.Dispose();
        Assert.True(slot.IsPanelLoading);

        second.Dispose();
        Assert.False(slot.IsPanelLoading);
        Assert.Equal(string.Empty, slot.LoadingMessage);

        _ = slot.BeginLoading("将被清除");
        slot.ClearLoading();
        Assert.False(slot.IsPanelLoading);
        Assert.Equal(string.Empty, slot.LoadingMessage);
    }

    [Fact]
    public async Task MicrostatesRefresh_TracksLoadingStateOnSuccessAndError()
    {
        var (vm, client) = CreateMicrostatesLoadingHarness();
        await using (vm)
        {
            await vm.InitializeAsync();
            var slot = vm.CreateStandaloneSlot(RecordingReviewViewModel.MicrostatesPanelId);

            var task = vm.RefreshMicrostatesSlotAsync(slot);
            Assert.True(slot.IsPanelLoading);
            Assert.Equal("正在计算脑电微状态…", slot.LoadingMessage);

            var sampleReq = new MicrostatesAnalyzeRequest(StartSeconds: 0.0, WindowSeconds: 30.0);
            client.Pending.SetResult(BuildSampleMicrostatesResponse("rec-loading", sampleReq));
            await task;

            Assert.False(slot.IsPanelLoading);
            Assert.Equal(string.Empty, slot.LoadingMessage);
        }

        var (failingVm, failingClient) = CreateMicrostatesLoadingHarness();
        await using (failingVm)
        {
            await failingVm.InitializeAsync();
            var failingSlot = failingVm.CreateStandaloneSlot(RecordingReviewViewModel.MicrostatesPanelId);

            var failTask = failingVm.RefreshMicrostatesSlotAsync(failingSlot);
            Assert.True(failingSlot.IsPanelLoading);

            failingClient.Pending.SetException(new InvalidOperationException("模拟计算失败"));
            await failTask;

            Assert.False(failingSlot.IsPanelLoading);
            Assert.Equal(string.Empty, failingSlot.LoadingMessage);
            Assert.Equal(ReviewResultState.Failed, failingSlot.ResultState);
            Assert.Contains("重试", failingSlot.DispatchNotice);
            failingClient.Pending = new(TaskCreationOptions.RunContinuationsAsynchronously);
            var retry = failingVm.RefreshMicrostatesSlotAsync(failingSlot);
            Assert.Equal(ReviewResultState.Computing, failingSlot.ResultState);
            failingClient.Pending.SetResult(BuildSampleMicrostatesResponse("rec-loading", new(WindowSeconds: 30.0)));
            await retry;
            Assert.Equal(ReviewResultState.Ready, failingSlot.ResultState);
            Assert.False(failingSlot.ShowDispatchNotice);
        }
    }
}
