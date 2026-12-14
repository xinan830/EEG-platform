using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using BrainPlatform.Desktop.Modules.Review.Views;
using BrainPlatform.Desktop.Modules.Review.Views.Microstates;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    private sealed class FakeMicrostatesAlgorithmClient : IAlgorithmClient, IMicrostatesClient
    {
        public int Calls { get; private set; }
        public MicrostatesAnalyzeRequest? LastRequest { get; private set; }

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

        public Task<MicrostatesAnalyzeResponse> ComputeMicrostatesAsync(
            string recordingId,
            MicrostatesAnalyzeRequest request,
            CancellationToken cancellationToken = default)
        {
            Calls++;
            LastRequest = request;
            return Task.FromResult(BuildSampleMicrostatesResponse(recordingId, request));
        }
    }

    internal static MicrostatesAnalyzeResponse BuildSampleMicrostatesResponse(
        string recordingId,
        MicrostatesAnalyzeRequest request)
    {
        var grid = Enumerable.Range(0, 5)
            .Select(r => (IReadOnlyList<double?>)Enumerable.Range(0, 5).Select(c => (double?)(r - c) * 0.5).ToArray())
            .ToArray();
        var classes = new[]
        {
            new MicrostateClassSummary(0, "MS1", "数据驱动状态 MS1", "#EF4444", 0.22, 76.4, 3.9, 0.23, [1.2, -1.2], [new("F4", 0.4, -0.4, 1.2)], 5, 5, grid),
            new MicrostateClassSummary(1, "MS2", "数据驱动状态 MS2", "#3B82F6", 0.19, 69.1, 3.5, 0.20, [-1.2, 1.2], [new("F3", -0.4, -0.4, 1.2)], 5, 5, grid),
            new MicrostateClassSummary(2, "MS3", "数据驱动状态 MS3", "#10B981", 0.31, 92.8, 4.8, 0.32, [0.9, -0.9], [new("Fz", 0.0, -0.4, 0.9)], 5, 5, grid),
            new MicrostateClassSummary(3, "MS4", "数据驱动状态 MS4", "#F59E0B", 0.28, 82.3, 4.2, 0.25, [0.7, -0.7], [new("Cz", 0.0, 0.0, 0.7)], 5, 5, grid),
        };
        double[][] noSelf =
        [
            [0.0, 0.25, 0.45, 0.30],
            [0.20, 0.0, 0.40, 0.40],
            [0.35, 0.30, 0.0, 0.35],
            [0.30, 0.25, 0.45, 0.0],
        ];
        double[][] withSelf =
        [
            [0.45, 0.14, 0.25, 0.16],
            [0.12, 0.40, 0.24, 0.24],
            [0.21, 0.18, 0.40, 0.21],
            [0.18, 0.15, 0.27, 0.40],
        ];
        return new MicrostatesAnalyzeResponse(
            RecordingId: recordingId,
            RequestedStartSeconds: request.StartSeconds,
            RequestedWindowSeconds: request.WindowSeconds,
            ActualStartSeconds: request.StartSeconds,
            ActualEndSeconds: request.StartSeconds + request.WindowSeconds,
            DurationMs: request.WindowSeconds * 1000.0,
            CleanDurationSeconds: request.WindowSeconds,
            RawSampleRateHz: 200.0,
            EffectiveSampleRateHz: 200.0,
            ClusterCount: request.ClusterCount,
            Bandpass: request.Bandpass,
            MinSegmentMs: request.MinSegmentMs,
            SmoothWindowMs: request.SmoothWindowMs,
            Channels: ["Fp1", "Fp2", "F3", "F4", "C3", "C4", "O1", "O2"],
            ExcludedNonCorticalChannels: ["A1"],
            GfpPeakCount: 420,
            UsedGfpPeakCount: 420,
            MaxAbsUv: 2.5,
            Classes: classes,
            Segments:
            [
                new(0, 0.0, 80.0),
                new(2, 80.0, 170.0),
                new(3, 170.0, 260.0),
                new(1, 260.0, 340.0),
            ],
            GfpUv: [1.1, 2.4, 1.8, 2.9, 1.3],
            GfpStepMs: 5.0,
            TransitionMatrix: noSelf,
            ExpectedTransitionMatrix: noSelf,
            TransitionMatrixWithSelf: withSelf,
            GlobalGev: 0.825,
            GlobalMeanDurationMs: 80.2,
            TransitionFrequencyHz: 15.6,
            ShannonEntropyBits: 1.86,
            DominantSequence: "MS1 → MS3 → MS4 → MS2",
            Warnings: [],
            AlgorithmVersion: "pycrostates-modkmeans-v2");
    }

    [Fact]
    public void MicrostatesViewModel_SwitchesTransitionModesAndExportsCsv()
    {
        var vm = new MicrostatesReviewAnalysisViewModel();
        var req = new MicrostatesAnalyzeRequest(StartSeconds: 5.0, WindowSeconds: 30.0);
        var resp = BuildSampleMicrostatesResponse("rec-1", req);

        vm.ApplyResponse(resp, playbackPositionSeconds: 8.0);

        Assert.True(vm.HasData);
        Assert.Equal(4, vm.Classes.Count);
        Assert.Equal(5, vm.GlobalMetrics.Count);
        Assert.Equal(0.0, vm.ActiveTransitionMatrix[0][0]);
        Assert.Equal(3000.0, vm.CursorRelativeMs);

        vm.ShowSelfTransitions = true;
        Assert.Equal(0.45, vm.ActiveTransitionMatrix[0][0]);

        var csv = vm.BuildCsvContent();
        Assert.NotNull(csv);
        Assert.Contains("TransitionMatrix_NoSelf,MS1,MS2,MS3,MS4", csv);
        Assert.Contains("DominantSequence,MS1 → MS3 → MS4 → MS2", csv);
    }

    [Fact]
    public void MicrostateTopomapRenderer_BuildsFrozenBitmap()
    {
        var resp = BuildSampleMicrostatesResponse("rec-1", new MicrostatesAnalyzeRequest());
        var bmp = MicrostateTopomapRenderer.BuildBitmap(
            resp.Classes[0].GridValues,
            resp.Classes[0].GridWidth,
            resp.Classes[0].GridHeight,
            resp.MaxAbsUv);

        Assert.NotNull(bmp);
        Assert.True(bmp!.IsFrozen);
        Assert.Equal(5, bmp.PixelWidth);
        Assert.Equal(5, bmp.PixelHeight);
    }

    [Fact]
    public async Task RecordingReviewViewModel_OpensMicrostatesPanelAndSeeks()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["F3"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("F3-REF", "F3-REF", "F3", "V", true, null)], profile.Id);
        var client = new FakeMicrostatesAlgorithmClient();
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "ms.edf", ".edf", "sha", 200.0, 100.0,
            ["Fp1", "Fp2", "F3", "F4", "C3", "C4", "O1", "O2"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 100);
        await using var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/microstates-fixture",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.SeekAsync(20);

        await vm.OpenAnalysisAsync(RecordingReviewViewModel.MicrostatesPanelId);

        Assert.True(vm.IsMicrostatesAnalysisPanelOpen);
        Assert.True(vm.IsMicrostatesSlotOpen);
        Assert.Equal(1, client.Calls);
        Assert.Equal("2-20", client.LastRequest?.Bandpass);
        Assert.True(vm.MicrostatesAnalysis.HasData);

        await vm.SeekFromMicrostatesAsync(1500.0);
        Assert.InRange(vm.PositionSeconds, 1.4, 1.6);

        await vm.CloseAnalysisAsync(RecordingReviewViewModel.MicrostatesPanelId);
        Assert.False(vm.IsMicrostatesSlotOpen);
    }

    [Fact]
    public void MicrostatesReviewAnalysisPanel_InstantiatesWithoutMissingResources()
    {
        Exception? failure = null;
        var thread = new Thread(() =>
        {
            try
            {
                var panel = new MicrostatesReviewAnalysisPanel();
                Assert.NotNull(panel);
            }
            catch (Exception ex)
            {
                failure = ex;
            }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();

        Assert.Null(failure);
    }
}
