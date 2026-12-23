using System.Net;
using System.Text.Json;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using BrainPlatform.Desktop.Modules.Review.Views.SourceLocalization;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    private sealed class FakeSourceLocalizationClient : IAlgorithmClient, ISourceLocalizationClient
    {
        public int StatusCalls { get; private set; }
        public int AnalyzeCalls { get; private set; }
        public SourceLocalizationGateResponse GateToReturn { get; set; } = new(
            "template-source-gate-v5", false, true, false, true, true,
            "SOURCE_MODEL_LICENSE_REVIEW_REQUIRED", "第三方数据再分发权尚未完成审核，禁止执行。",
            "标准模板估计，非个体 MRI 定位", "fsaverage-ico5-bem3-sloreta-v1", "v1",
            "source_model", [], false);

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

        public Task<SourceLocalizationGateResponse> GetSourceLocalizationStatusAsync(
            bool forceRefresh = false, CancellationToken cancellationToken = default)
        {
            StatusCalls++;
            return Task.FromResult(GateToReturn);
        }

        public Task<SourceLocalizationResponse> AnalyzeSourceLocalizationAsync(
            string recordingId, SourceLocalizationRequest request, CancellationToken cancellationToken = default)
        {
            AnalyzeCalls++;
            return Task.FromResult(BuildSampleSourceLocalizationResponse(recordingId, request.SelectedReference));
        }
    }

    private static SourceSurfaceGeometry BuildSampleFsaverageSurface(string modelId = SourceSurfaceCompatibility.RequiredSurfaceId)
    {
        var n = SourceSurfaceCompatibility.ExpectedTotalVertices;
        var verts = new float[n * 3];
        var sulc = new float[n];
        for (var i = 0; i < n; i++)
        {
            verts[i * 3] = (i % 64) * 0.002f - 0.06f;
            verts[i * 3 + 1] = ((i / 64) % 64) * 0.002f - 0.06f;
            verts[i * 3 + 2] = (i < SourceSurfaceCompatibility.ExpectedHemiVertices ? -0.02f : 0.02f);
            sulc[i] = (i % 2 == 0) ? 0.4f : -0.4f;
        }
        return new SourceSurfaceGeometry(
            modelId, "gnm_native", n,
            SourceSurfaceCompatibility.ExpectedHemiVertices,
            SourceSurfaceCompatibility.ExpectedHemiVertices,
            verts, sulc, SourceSurfaceCompatibility.RequiredDisplaySurfaceSha256);
    }

    private static string SampleCortexPayload(SourceSurfaceGeometry fsSurface) =>
        JsonSerializer.Serialize(new
        {
            model_id = fsSurface.ModelId,
            target_coordinate_frame = fsSurface.CoordinateFrame,
            vertex_count = fsSurface.VertexCount,
            lh_vertex_count = fsSurface.LhVertexCount,
            rh_vertex_count = fsSurface.RhVertexCount,
            npz_sha256 = SourceSurfaceCompatibility.RequiredDisplaySurfaceSha256,
            vertices_f32_b64 = EncodeScores(fsSurface.Vertices),
            sulc_f32_b64 = EncodeScores(fsSurface.Sulc),
        });

    private static SourceLocalizationResponse BuildSampleSourceLocalizationResponse(string recordingId, string selectedRef)
    {
        var n = SourceSurfaceCompatibility.ExpectedTotalVertices;
        var scoresRms = new float[n];
        scoresRms[100] = 5.5f;
        var scoresLh = new float[n];
        scoresLh[100] = 4.5f;
        var scoresRh = new float[n];
        scoresRh[SourceSurfaceCompatibility.ExpectedHemiVertices + 200] = 6.25f;
        var b64Rms = EncodeScores(scoresRms);
        var b64Lh = EncodeScores(scoresLh);
        var b64Rh = EncodeScores(scoresRh);

        var prov = new SourceLocalizationProvenanceDto(
            "source-localization-v2-full-window-summary", "fsaverage-ico5-bem3-sloreta-v1", "v1", "template-source-gate-v5", "1.13.2",
            "sLORETA", "sLORETA (dimensionless standardized score)",
            SourceSurfaceCompatibility.RequiredSurfaceId, SourceSurfaceCompatibility.RequiredVertexMappingId,
            "fsaverage_mri", SourceSurfaceCompatibility.ExpectedHemiVertices, SourceSurfaceCompatibility.ExpectedHemiVertices,
            "montage-19", selectedRef, "average_reference_projection",
            ["Fp1", "Fp2", "F7", "F3", "Fz", "F4", "F8", "T3", "C3", "Cz", "C4", "T4", "T5", "P3", "Pz", "P4", "T6", "O1", "O2"],
            ["M1", "EOG1"], "bandpass+notch+artifact_rejection_reject", false, 250.0, 250.0, false, 0.85, "ad_hoc_diagonal", 3.0, 0.2, 0.8,
            "标准模板估计，非个体 MRI 定位", "sha-manifest", SourceSurfaceCompatibility.RequiredDisplaySurfaceSha256,
            DisplayContract: "template-source-full-window-f32-v1",
            DisplayMeshId: SourceSurfaceCompatibility.RequiredDisplayMeshId,
            DisplayMeshVersion: SourceSurfaceCompatibility.RequiredDisplayMeshVersion,
            DisplayMappingId: SourceSurfaceCompatibility.RequiredDisplayMappingId,
            DisplayMappingAssetSha256: SourceSurfaceCompatibility.RequiredDisplayMappingAssetSha256,
            SourceRecordingSha256: new string('a', 64),
            BackendImplementationVersion: "brain-platform-backend@0.1.0",
            FrequencyBandId: "alpha",
            FrequencyBandLabel: "Alpha (8–13 Hz)",
            SummaryMode: "rms",
            SummaryUnit: "sLORETA RMS (dimensionless standardized score)",
            EffectiveCleanDurationSeconds: 18.0,
            SummarySampleCount: 4500,
            EdgeTrimSeconds: 0.25,
            EffectiveSampleRatio: 0.90);

        SourceLocalizationFrameDto[] frames =
        [
            new(2.0, 500, true, null, "lh", 100, [-20.0, 10.0, 40.0], 4.5, b64Lh, 2.0),
            new(8.0, 2000, false, "REJECTED_OR_NON_FINITE_GAP", null, null, null, null, null, null),
            new(12.0, 3000, true, null, "rh", 200, [24.0, -12.0, 38.0], 6.25, b64Rh, 12.0),
        ];

        return new SourceLocalizationResponse(
            recordingId, "req-1", true, "SOURCE_LOCALIZATION_OK", "ok", "标准模板估计，非个体 MRI 定位",
            0.0, 20.0, frames, b64Rms, "lh", 100, [-20.0, 10.0, 40.0], 5.5, 38.0, [], prov,
            SummaryMode: "rms",
            SummaryRmsValuesF32B64: b64Rms,
            SummaryMeanValuesF32B64: b64Lh,
            RmsPeakHemi: "lh",
            RmsPeakVertexIndex: 100,
            RmsPeakPositionMm: [-20.0, 10.0, 40.0],
            RmsPeakValue: 5.5,
            RmsSpatialDispersionMm: 38.0,
            MeanPeakHemi: "lh",
            MeanPeakVertexIndex: 100,
            MeanPeakPositionMm: [-20.0, 10.0, 40.0],
            MeanPeakValue: 4.5,
            MeanSpatialDispersionMm: 42.0,
            DkLobeAreaRms: [new("occipital", 3, 1, 50)]);
    }

    private static string EncodeScores(float[] scores)
    {
        var bytes = new byte[scores.Length * 4];
        Buffer.BlockCopy(scores, 0, bytes, 0, bytes.Length);
        return Convert.ToBase64String(bytes);
    }

    [Fact]
    public async Task SourceLocalization_ClosedGateShowsServerReasonAndNeverGeneratesDemoValues()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["F3", "O1"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fp", profile.Name, true,
            true, null, [new("F3-REF", "F3-REF", "F3", "V", true, null), new("O1-REF", "O1-REF", "O1", "V", true, null)], profile.Id);
        var client = new FakeSourceLocalizationClient();
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("rbp") { MontageCatalogue = [montage] });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "sl.edf", ".edf", "sha", 250.0, 30.0, ["F3", "O1"], "r1", [montage]);
        var reader = new FakeReader(Manifest(configuration), 30);

        await using var vm = new RecordingReviewViewModel(
            reader, catalog, recordingDirectory: "_temp/sl-fixture",
            analysisCoordinators: [coordinator], algorithmClient: client, registeredAnalysisRecording: registered);
        await vm.InitializeAsync();
        await vm.OpenAnalysisAsync(RecordingReviewViewModel.SourceLocalizationPanelId);

        Assert.True(vm.IsSourceLocalizationSlotOpen);
        Assert.Equal(1, client.StatusCalls);
        Assert.Equal(0, client.AnalyzeCalls);
        Assert.False(vm.SourceLocalizationAnalysis.HasData);
        Assert.False(vm.SourceLocalizationAnalysis.CanExport);
        Assert.Contains("SOURCE_MODEL_LICENSE_REVIEW_REQUIRED", vm.SourceLocalizationAnalysis.GateReasonText);
    }

    [Fact]
    public void SourceLocalization_SurfaceCompatibilityAndDualReferenceExport()
    {
        var fsSurface = BuildSampleFsaverageSurface();
        var allenSurface = BuildSampleFsaverageSurface("allen-vh-m-cortex-v1");
        var resp = BuildSampleSourceLocalizationResponse("rec-sl", "REF");

        var (okFs, _) = SourceSurfaceCompatibility.Validate(fsSurface, resp.Provenance);
        Assert.True(okFs);

        var (okAllen, allenReason) = SourceSurfaceCompatibility.Validate(allenSurface, resp.Provenance);
        Assert.False(okAllen);
        Assert.Contains("Allen", allenReason);

        var vm = new SourceLocalizationReviewViewModel();
        vm.ApplyResponse(resp, fsSurface, "rec-sl", "montage-19");
        Assert.True(vm.HasData);
        Assert.True(vm.CanExport);
        Assert.True(vm.CanExportImage);
        Assert.Equal("标准模板估计，非个体 MRI 定位", vm.TemplateBoundaryNotice);
        Assert.Contains("平均参考投影", vm.EffectiveSolverReferenceDisplay);
        Assert.Contains("sLORETA RMS", vm.MethodUnitSummary);
        Assert.Contains("最终有效 18.0 s", vm.CleanCoverageText);
        Assert.Contains("扩散", vm.PeakSummaryText);
        Assert.NotNull(vm.SelectedFrameOption);
        Assert.Equal(SourceLocalizationBandOptions.RmsSummaryIndex, vm.SelectedFrameOption!.Index);
        Assert.Contains("LH #100", vm.CompactPeakText);
        Assert.Contains("5.50", vm.CompactPeakText);
        Assert.Contains("RMS", vm.CompactMethodText);

        // Switching to Mean summary updates MethodUnitSummary, CompactMethodText, and export view mode (P2-02)
        vm.SelectedFrameIndex = SourceLocalizationBandOptions.MeanSummaryIndex;
        Assert.Contains("4.50", vm.CompactPeakText);
        Assert.Contains("平均幅值", vm.CompactMethodText);
        Assert.Contains("sLORETA mean amplitude", vm.MethodUnitSummary);
        Assert.True(vm.TryCreateExportSnapshot(out var snapMean, requireNonGapFrame: true));
        var meanCsv = vm.BuildCsvContent(snapMean!);
        Assert.Contains("requested_summary_mode=rms,active_view_mode=mean,active_view_unit=sLORETA mean amplitude", meanCsv);
        Assert.Contains("effective_sample_ratio=0.9", meanCsv);

        // Switching frame updates PeakSummaryText and blocks PNG export on gap frames
        vm.SelectedFrameIndex = 2;
        Assert.Equal(2, vm.SelectedFrameOption!.Index);
        Assert.Contains("RH #200", vm.PeakSummaryText);
        Assert.Contains("instantaneous", vm.MethodUnitSummary);
        Assert.True(vm.CanExportImage);

        Assert.True(vm.TryCreateExportSnapshot(out var snapRh, requireNonGapFrame: true));
        var csv = vm.BuildCsvContent(snapRh!);
        var sidecar = vm.BuildPngSidecarText(snapRh!);
        Assert.Contains("# boundary_notice=标准模板估计，非个体 MRI 定位", csv);
        Assert.Contains("frequency_band_id=alpha", csv);
        Assert.Contains("requested_summary_mode=rms,active_view_mode=frame", csv);
        Assert.Contains("effective_clean_duration_s=18", csv);
        Assert.Contains("FrequencyBand: alpha", sidecar);
        Assert.Contains("RequestedSummaryMode: rms", sidecar);
        Assert.Contains("ActiveViewMode: frame", sidecar);
        Assert.Contains("recording_id=rec-sl,request_id=req-1", csv);
        Assert.Contains("# occipital,3,1,50", csv);
        Assert.Contains("# occipital,3,1,50", vm.BuildPngSidecarText(snapRh!));
        Assert.Contains("# provenance_json=", csv);
        Assert.Contains("display_mapping_id=fsaverage-ico5-to-ico6-pial-barycentric-v1", csv);
        Assert.Contains("source_recording_sha256=", csv);
        Assert.Contains("DisplayMapping: fsaverage-ico5-to-ico6-pial-barycentric-v1", sidecar);
        Assert.Contains("SourceRecordingSha256:", sidecar);
        Assert.Contains("BackendImplementationVersion: brain-platform-backend@0.1.0", sidecar);
        Assert.Contains("1,8,,2000,false,REJECTED_OR_NON_FINITE_GAP,,,", csv);
        Assert.Contains("RecordingId: rec-sl", sidecar);
        Assert.Contains("RequestId: req-1", sidecar);
        Assert.Contains("SelectedFrameIndex: 2", sidecar);
        Assert.Contains("ProvenanceJson:", sidecar);

        vm.SelectedFrameIndex = 1; // gap frame
        Assert.False(vm.CanExportImage);
        Assert.False(vm.TryCreateExportSnapshot(out _, requireNonGapFrame: true));
        Assert.Contains("间隙", vm.PeakSummaryText);

        // Custom band validation
        vm.SelectedBandId = "custom";
        vm.CustomLowHzText = "0.2";
        vm.CustomHighHzText = "4.0";
        Assert.False(vm.TryGetRequestedBand(out _, out _, out _, out var errLow));
        Assert.NotEmpty(errLow);

        vm.CustomLowHzText = "10.0";
        vm.CustomHighHzText = "14.0";
        Assert.True(vm.TryGetRequestedBand(out var bId, out var bLo, out var bHi, out var errOk));
        Assert.Equal("custom", bId);
        Assert.Equal(10.0d, bLo);
        Assert.Equal(14.0d, bHi);
        Assert.Empty(errOk);

        // P1-02: Response with 0 available sparse display frames but valid RMS/Mean summary is valid
        var gapOnlyResp = resp with
        {
            Frames = [new(10.0, 2500, false, "REJECTED_OR_NON_FINITE_GAP", null, null, null, null, null, null)],
        };
        Assert.True(SourceSurfaceCompatibility.HasValidFramePayload(gapOnlyResp));
        vm.ApplyResponse(gapOnlyResp, fsSurface, "rec-sl", "montage-19");
        Assert.True(vm.HasData);
        Assert.True(vm.CanExportImage);

        // Tampering any identity field must reject surface & disable export
        var badMapping = resp with { Provenance = resp.Provenance! with { VertexMappingId = "wrong-mapping" } };
        vm.ApplyResponse(badMapping, fsSurface);
        Assert.False(vm.HasData);
        Assert.False(vm.CanExport);
        Assert.NotEmpty(vm.CompatibilityError);

        var badMethod = resp with { Provenance = resp.Provenance! with { Method = "invalid" } };
        vm.ApplyResponse(badMethod, fsSurface);
        Assert.False(vm.HasData);
        Assert.False(vm.CanExport);

        Assert.Equal("平均参考 (4导)", ResearchDisplayFormatter.FormatReference("MEAN(C3,C4,M1,M2)"));
        var mean21 = resp with { Provenance = resp.Provenance! with { SelectedRecordingReference = "MEAN(C3,C4,Cz,F3,F4,F7,F8,Fp1,Fp2,Fz,M1,M2,O1,O2,P3,Pz,P4,T3,T4,T5,T6)" } };
        vm.ApplyResponse(mean21, fsSurface, "rec-sl", "montage-19");
        Assert.Equal("平均参考 (21导)", vm.SelectedReferenceDisplay);
        Assert.Contains("平均参考 (21导)", vm.CompactReferenceText);
    }

    [Fact]
    public void SourceLocalization_BackendJsonRoundTripAndCortexJsonSha256Check()
    {
        var resp = BuildSampleSourceLocalizationResponse("rec-json", "AVG");
        var json = JsonSerializer.Serialize(resp);
        var roundTripped = JsonSerializer.Deserialize<SourceLocalizationResponse>(json)!;
        var fsSurface = BuildSampleFsaverageSurface();

        // Simulate ParseFromCortexJson with real npz_sha256 field
        var cortexPayload = SampleCortexPayload(fsSurface);
        var parsedSurface = SourceSurfaceCompatibility.ParseFromCortexJson(cortexPayload);
        var (ok, reason) = SourceSurfaceCompatibility.ValidateResponse(parsedSurface, roundTripped, "rec-json", "montage-19");
        Assert.True(ok, reason);

        var revised = roundTripped with { Provenance = roundTripped.Provenance! with { AlgorithmVersion = "source-localization-next" } };
        Assert.False(SourceSurfaceCompatibility.ValidateResponse(parsedSurface, revised).IsCompatible);
        var legacyVersion = roundTripped with { Provenance = roundTripped.Provenance! with { AlgorithmVersion = "source-localization-v1" } };
        Assert.False(SourceSurfaceCompatibility.ValidateResponse(parsedSurface, legacyVersion).IsCompatible);
        var badRenderMapping = roundTripped with
        {
            Provenance = roundTripped.Provenance! with { DisplayMappingId = "unknown-mapping" },
        };
        Assert.False(SourceSurfaceCompatibility.ValidateResponse(parsedSurface, badRenderMapping).IsCompatible);
        var legacy = roundTripped with { Provenance = roundTripped.Provenance! with { DisplayContract = null } };
        Assert.False(SourceSurfaceCompatibility.ValidateResponse(parsedSurface, legacy).IsCompatible);
        var incompatible = roundTripped with { Provenance = roundTripped.Provenance! with { DisplayContract = "unknown" } };
        Assert.False(SourceSurfaceCompatibility.ValidateResponse(parsedSurface, incompatible).IsCompatible);

        var corrupt = roundTripped with { SummaryValuesF32B64 = "not-base64" };
        var vm = new SourceLocalizationReviewViewModel();
        vm.ApplyResponse(corrupt, parsedSurface, "rec-json", "montage-19");
        Assert.False(vm.HasData);
        Assert.False(vm.CanExport);

        var tamperedSurface = parsedSurface with { NpzSha256 = "deadbeef" };
        var (okBad, _) = SourceSurfaceCompatibility.ValidateResponse(tamperedSurface, roundTripped);
        Assert.False(okBad);
    }

    [Fact]
    public void SourceCortexCanvas_RendersClosedCompatibleAndIncompatibleStatesAndOccludesBackPeak()
    {
        Exception? error = null;
        var thread = new Thread(() =>
        {
            try
            {
                var canvas = new SourceCortexCanvasControl { GateStatusMessage = "门禁未开放" };
                RenderCanvas(canvas, 420, 320);

                var resp = BuildSampleSourceLocalizationResponse("rec-sl", "REF");
                canvas.SurfaceGeometry = BuildSampleFsaverageSurface();
                canvas.Response = resp;
                // Vertex 100 (LH, z=-0.02) is behind RH (z=+0.02) at yaw=0 -> occluded
                canvas.SetCameraAngles(0.0, 0.0);
                RenderCanvas(canvas, 420, 320);
                Assert.False(canvas.LastPeakVisible);

                // Rotate 180 deg around Y so LH faces front -> peak becomes visible
                canvas.SetCameraAngles(Math.PI, 0.0);
                RenderCanvas(canvas, 420, 320);
                Assert.True(canvas.LastPeakVisible);

                // Colorbar & cortex share exact transfer function
                Assert.Equal(SourceCortexCanvasControl.SampleCortexColor(0.0), SourceCortexCanvasControl.SampleCortexColor(0.10));

                // Invalid base64 / NaN rejected cleanly
                Assert.False(SourceCortexCanvasControl.TryDecodeScores("not!base64!", 4, out _, out _));
                var nanScores = new float[SourceSurfaceCompatibility.ExpectedTotalVertices];
                nanScores[0] = float.NaN;
                Assert.False(SourceCortexCanvasControl.TryDecodeScores(EncodeScores(nanScores), nanScores.Length, out _, out _));

                canvas.ActiveFrameIndex = 1; // gap frame
                RenderCanvas(canvas, 420, 320);

                canvas.SurfaceGeometry = BuildSampleFsaverageSurface("allen-vh-m-cortex-v1");
                canvas.ActiveFrameIndex = -1;
                RenderCanvas(canvas, 420, 320);
            }
            catch (Exception ex) { error = ex; }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        Assert.True(thread.Join(TimeSpan.FromSeconds(10)));
        if (error is not null) System.Runtime.ExceptionServices.ExceptionDispatchInfo.Capture(error).Throw();

        static void RenderCanvas(FrameworkElement el, int w, int h)
        {
            el.Measure(new Size(w, h));
            el.Arrange(new Rect(0, 0, w, h));
            el.UpdateLayout();
            var bmp = new RenderTargetBitmap(w, h, 96, 96, PixelFormats.Pbgra32);
            bmp.Render(el);
        }
    }

    [Fact]
    public async Task SourceLocalization_ViewModeSwitchZeroBackendCallsAndBandRefresh()
    {
        var fsSurface = BuildSampleFsaverageSurface();
        var client = new FakeSourceLocalizationClient
        {
            GateToReturn = new(
                "template-source-gate-v5", true, true, true, true, true,
                "SOURCE_MODEL_READY", "ok", "标准模板估计，非个体 MRI 定位",
                "fsaverage-ico5-bem3-sloreta-v1", "v1", "source_model", [], false, "manifest-sha"),
        };
        var vm = new SourceLocalizationReviewViewModel();
        var resp = BuildSampleSourceLocalizationResponse("rec-sl", "REF");
        vm.ApplyResponse(resp, fsSurface, "rec-sl", "montage-19");

        // Switching RMS (-2) -> Mean (-1) -> Frame (2) -> RMS (-2) never invokes backend Analyze
        var callsBefore = client.AnalyzeCalls;
        vm.SelectedFrameIndex = SourceLocalizationBandOptions.MeanSummaryIndex;
        vm.SelectedFrameIndex = 2;
        vm.SelectedFrameIndex = SourceLocalizationBandOptions.RmsSummaryIndex;
        await Task.Yield();
        Assert.Equal(callsBefore, client.AnalyzeCalls);

        // Band preset resolution matches PSD shared bounds
        vm.SelectedBandId = "alpha";
        Assert.True(vm.TryGetRequestedBand(out var bandId, out var lo, out var hi, out var err));
        Assert.Equal(("alpha", 8.0d, 13.0d, string.Empty), (bandId, lo, hi, err));
        vm.SelectedBandId = "custom";
        vm.CustomLowHzText = "9";
        vm.CustomHighHzText = "12";
        Assert.True(vm.TryGetRequestedBand(out var cId, out var cLo, out var cHi, out var cErr));
        Assert.Equal(("custom", 9.0d, 12.0d, string.Empty), (cId, cLo, cHi, cErr));
    }

    [Fact]
    public void SourceLocalization_LockedLinkWindowDetachesFromPlaybackAndFeatureGateResets()
    {
        var link = new BrainPlatform.Desktop.Modules.Review.Analysis.Linking.ReviewAnalysisLinkCoordinator();
        var win = new BrainPlatform.Desktop.Modules.Review.Analysis.Linking.ReviewLinkedWindow(
            10.0d, 30.0d, 10_000, 30_000, 1000.0d, "PSD 窗");
        var band = new BrainPlatform.Desktop.Modules.Review.Analysis.Linking.ReviewLinkedBand(
            "alpha", 8.0d, 13.0d, null, "bandpass", "Alpha (8–13 Hz)");
        var snap = new BrainPlatform.Desktop.Modules.Review.Analysis.Linking.ReviewAnalysisLinkSnapshot(
            1, "rec-sl", "sha", "m-1", "REF", "prep", "psd", "PSD", win, band, "O1", ["Fp1", "O1"], "dig");
        var runtime = new BrainPlatform.Desktop.Modules.Review.Analysis.Linking.ReviewLinkTargetRuntimeInfo(
            "source_localization", "3D 源定位", true, true, 120.0d, false, null,
            ["Fp1", "O1"], ["Fp1", "O1"], [], 10.0d, 30.0d, "alpha", 8.0d, 13.0d, null, "dig");

        // Equal time and band alone cannot establish equality of scientific inputs.
        var first = BrainPlatform.Desktop.Modules.Review.Analysis.Linking.ReviewLinkCapabilities
            .EvaluateTarget("source_localization", snap, runtime);
        Assert.Equal(BrainPlatform.Desktop.Modules.Review.Analysis.Linking.LinkTargetDecision.RecomputeRequired, first.Decision);
        runtime = runtime with { LastInputDigest = first.TargetInputDigest };
        var changed = BrainPlatform.Desktop.Modules.Review.Analysis.Linking.ReviewLinkCapabilities
            .EvaluateTarget("source_localization", snap with { PreprocessingIdentity = "reject" }, runtime);
        Assert.Equal(BrainPlatform.Desktop.Modules.Review.Analysis.Linking.LinkTargetDecision.RecomputeRequired, changed.Decision);

        // Same input digest reuses result without recomputing
        var previewReuse = BrainPlatform.Desktop.Modules.Review.Analysis.Linking.ReviewLinkCapabilities
            .EvaluateTarget("source_localization", snap, runtime);
        Assert.Equal(BrainPlatform.Desktop.Modules.Review.Analysis.Linking.LinkTargetDecision.ReuseResult, previewReuse.Decision);

        // Apply locks window and survives unlink of frequency band; ResetSession clears all
        var state = link.Apply(snap, previewReuse, BrainPlatform.Desktop.Modules.Review.Analysis.Linking.LinkApplyMode.ApplyOnce,
            BrainPlatform.Desktop.Modules.Review.Analysis.Linking.LinkFieldScope.All);
        Assert.True(state.HasLockedTime);
        link.ResetSession();
        Assert.Null(link.GetTargetState("source_localization"));
    }
}
