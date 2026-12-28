using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using Xunit;

namespace BrainPlatform.Desktop.Tests;

public sealed class ReviewExecutionSnapshotTests
{
    private static AnalysisExecutionSnapshotDto CreateSnapshot(
        string pipelineKind = "standard_preprocessing",
        bool dependsOnMontage = true,
        bool dependsOnPreprocessing = true,
        bool dependsOnBadChannels = true,
        bool dependsOnArtifactRejection = true,
        bool dependsOnArtifactRemoval = true,
        bool dependsOnFilter = true,
        string selectedMontageId = "avg",
        string selectedRef = "AVG",
        string effectiveRef = "AVG",
        string badPolicy = "none",
        string artPolicy = "none",
        string remMethod = "none",
        int[]? ics = null,
        double? lo = 1.0,
        double? hi = 40.0,
        double? notch = 50.0) => new(
        SchemaVersion: "execution-snapshot-v1",
        OverallStatus: "ok",
        AlgorithmId: "psd",
        AlgorithmLabel: "PSD 功率谱",
        AlgorithmVersion: "1.0.0",
        PipelineKind: pipelineKind,
        DependencyScope: new(dependsOnMontage, dependsOnPreprocessing, dependsOnBadChannels,
            dependsOnArtifactRejection, dependsOnArtifactRemoval, dependsOnFilter,
            dependsOnMontage ? null : "独立固定管线"),
        DataInput: new(21, 19, ["Fp1", "Fp2"], ["M1", "M2"], selectedMontageId, selectedRef, effectiveRef, 1000, 250, "µV²/Hz", "ok"),
        TimeWindow: new(30, 80, 30, 80, 50, 48, 2, 0.96, 12000, "window"),
        SignalProcessing: new(
            PreprocessingEnabled: badPolicy != "none" || artPolicy != "none" || remMethod != "none",
            PipelineMode: badPolicy != "none" || artPolicy != "none" || remMethod != "none"
                ? "scientific_preprocessing" : "raw_or_filter_only",
            AppliedSteps: ["带通滤波 1–40 Hz", "50 Hz 陷波"],
            FilterLowHz: lo, FilterHighHz: hi, NotchHz: notch, FilterPhase: "zero_phase",
            BadChannelPolicy: badPolicy, BadChannels: [],
            ArtifactRejectionPolicy: artPolicy, ArtifactRejectedDurationSeconds: 2.0, ArtifactSegmentCount: 1,
            ArtifactRemovalMethod: remMethod, ArtifactRemovalApplied: remMethod != "none", ArtifactRemovalReason: null,
            IcaExcludedComponents: ics ?? [], IcaConfirmed: remMethod == "ica_infomax", IcaFitFingerprint: "fp1",
            PreprocessingIdentity: "id1"),
        AlgorithmParams: [new("welch_window", "窗函数", "hann")],
        QualityChecks: [new("channels_ok", "ok", "通道身份检查通过")],
        Reproducibility: new("rec_123456789012", "a", "d", "2026-12-28T00:00:00Z"));

    [Fact]
    public void DriftDetection_FlagsReferenceAndIcaChanges_WithoutComparingDisplayFilter()
    {
        var snap = CreateSnapshot(selectedMontageId: "avg", selectedRef: "AVG", remMethod: "ica_infomax", ics: [2, 5], lo: 1, hi: 50, notch: 50);
        var current = new ReviewCurrentSettingsContext(
            MontageId: "ref",
            ReferenceLabel: "REF",
            PreprocessingEnabled: true,
            BadChannelPolicy: "none",
            BadChannels: [],
            ArtifactRejectionPolicy: "none",
            ArtifactRemovalMethod: "ica_infomax",
            ConfirmedIcaExcluded: [2],
            FilterLowHz: 1,
            FilterHighHz: 30,
            NotchHz: 50,
            CursorModeLabel: "手动按窗",
            LinkStatusLabel: "未联动");

        var state = ReviewExecutionSnapshotDiff.BuildState(snap, current);

        Assert.True(state.HasDrift);
        Assert.Equal("changed", state.StatusLevel);
        Assert.Equal("设置已变", state.StatusText);
        Assert.Contains(state.DriftRows, r => r.FieldLabel == "参考导联" && r.LastComputedValue == "AVG" && r.CurrentSettingValue == "REF");
        Assert.Contains(state.DriftRows, r => r.FieldLabel == "去伪迹");
        Assert.DoesNotContain(state.DriftRows, r => r.FieldLabel == "滤波范围");
    }

    [Fact]
    public void DisplayFilterChange_NeverTriggersScientificDrift()
    {
        var snap = CreateSnapshot(selectedMontageId: "avg", selectedRef: "AVG", lo: 1, hi: 50, notch: 50);
        var current = new ReviewCurrentSettingsContext(
            MontageId: "avg",
            ReferenceLabel: "AVG",
            PreprocessingEnabled: false,
            BadChannelPolicy: "none",
            BadChannels: [],
            ArtifactRejectionPolicy: "none",
            ArtifactRemovalMethod: "none",
            ConfirmedIcaExcluded: [],
            FilterLowHz: 1,
            FilterHighHz: 30,
            NotchHz: 50,
            CursorModeLabel: "全段查表",
            LinkStatusLabel: "未联动");

        var state = ReviewExecutionSnapshotDiff.BuildState(snap, current);

        Assert.False(state.HasDrift);
        Assert.Equal("ok", state.StatusLevel);
    }

    [Fact]
    public void IndependentFixedPipeline_NeverDriftsWhenViewerSettingsChange()
    {
        var snap = CreateSnapshot(
            pipelineKind: "independent_fixed_pipeline",
            dependsOnMontage: false,
            dependsOnPreprocessing: false,
            dependsOnBadChannels: false,
            dependsOnArtifactRejection: false,
            dependsOnArtifactRemoval: false,
            dependsOnFilter: false);
        var current = new ReviewCurrentSettingsContext(
            "ref", "REF", true, "interpolate", ["F7"], "reject", "ica_infomax", [1, 3], 1, 70, 60, "全段查表", "未联动");

        var state = ReviewExecutionSnapshotDiff.BuildState(snap, current);

        Assert.False(state.HasDrift);
        Assert.Equal("ok", state.StatusLevel);
        Assert.True(state.HasIsolationNotice);
    }

    [Fact]
    public void StftScope_IgnoresArtifactRemovalChanges()
    {
        var snap = CreateSnapshot(dependsOnArtifactRemoval: false, remMethod: "none");
        var current = new ReviewCurrentSettingsContext(
            "avg", "AVG", true, "none", [], "none", "ica_infomax", [2], 1, 40, 50, "全段查表", "未联动");

        var state = ReviewExecutionSnapshotDiff.BuildState(snap, current);

        Assert.False(state.HasDrift);
        Assert.Equal("ok", state.StatusLevel);
    }

    [Fact]
    public void Parser_ExtractsSnapshotFromProvenanceDictionary()
    {
        var snap = CreateSnapshot();
        var json = ExecutionSnapshotParser.SerializePrettyJson(snap);
        using var doc = JsonDocument.Parse($"{{\"execution_snapshot\": {json}}}");
        var extracted = ExecutionSnapshotParser.TryExtractFromProvenance(doc.RootElement);
        Assert.NotNull(extracted);
        Assert.Equal("execution-snapshot-v1", extracted!.SchemaVersion);
        Assert.Equal("PSD 功率谱", extracted.AlgorithmLabel);
        Assert.Equal(0.96, extracted.TimeWindow.ValidCoverageRatio);
    }

    [Fact]
    public void DynamicWindowAdapter_ExtractsExecutionSnapshotFromResultProvenance()
    {
        var snap = CreateSnapshot(selectedMontageId: "avg", selectedRef: "AVG");
        var snapJson = ExecutionSnapshotParser.SerializePrettyJson(snap);
        using var provDoc = JsonDocument.Parse($"{{\"execution_snapshot\": {snapJson}}}");
        using var idDoc = JsonDocument.Parse("{\"recording_id\":\"rec-1\",\"scientific_version\":\"1.0.0\",\"implementation_identity\":\"impl-1\"}");
        var dynamic = new DynamicWindowResponse(
            SessionId: "sess-1",
            WindowId: "win-1",
            RequestId: "req-1",
            State: "ready",
            Identity: idDoc.RootElement.Clone(),
            Plan: new DynamicWindowPlanResponse(2500, 2500, 5000, 10.0, 20.0, "planned", null, null, 10.0),
            Range: new DynamicWindowRange(2500, 5000, 10.0, 20.0),
            Quality: "valid",
            Failure: null,
            Result: new DynamicWindowResultResponse(
                Identity: idDoc.RootElement.Clone(),
                State: "ready",
                OutputKind: "spectrum",
                Axes: null, AxisUnits: null, Arrays: null, ArrayUnits: null,
                Quality: "valid", Failure: null, Evidence: null,
                Provenance: provDoc.RootElement.Clone()));

        var preview = ReviewWindowAnalysisAdapter.ToWindowPreview(dynamic, "rec-1", 2500);

        Assert.NotNull(preview.ExecutionSnapshot);
        Assert.Equal("execution-snapshot-v1", preview.ExecutionSnapshot!.SchemaVersion);
        Assert.Equal("PSD 功率谱", preview.ExecutionSnapshot.AlgorithmLabel);
    }

    [Fact]
    public void RawDictReference_IsSanitizedDefensivelyInWpf()
    {
        var raw = "{'mode': 'acquisition_montage_snapshot', 'analysis_montage': {'id': 'system-ant-ref', 'formulas': [{'name': 'Fp1-REF', 'negative_kind': 'originalhardwarereference'}]}}";
        var snap = CreateSnapshot(selectedMontageId: "system-ant-ref", selectedRef: raw, effectiveRef: raw) with
        {
            QualityChecks = [new("reference_ok", "ok", $"参考导联：{raw}")],
        };
        var current = new ReviewCurrentSettingsContext(
            "system-ant-ref", "REF", false, "none", [], "none", "none", [], null, null, null, "全段查表", "未联动");

        var state = ReviewExecutionSnapshotDiff.BuildState(snap, current);

        var refRow = state.DataInputRows.Single(r => r.Label == "参考方式");
        Assert.Equal("原始硬件参考 (REF)", refRow.Value);
        Assert.Equal("REF", state.KpiChannelsSubtext);
        Assert.DoesNotContain(state.DataInputRows, r => r.Value.Contains('{'));
        Assert.DoesNotContain(state.QualityChecks, c => c.Message.Contains('{'));
    }

    [Fact]
    public void MontageSnapshotHashId_MatchesResolvedBackendId_AndDisplaysFriendlyName()
    {
        const string hashId = "analysis-montage-17af685f4c2a57a7aaa7e5dc442f2ffb7b3219a4b85dd478abd43b088247547f";
        var snap = CreateSnapshot(selectedMontageId: hashId, selectedRef: hashId, effectiveRef: hashId);
        var names = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            [hashId] = "POP默认通道配置 平均参考",
        };
        var current = new ReviewCurrentSettingsContext(
            MontageId: hashId,
            ReferenceLabel: "POP默认通道配置 平均参考",
            PreprocessingEnabled: false,
            BadChannelPolicy: "none",
            BadChannels: [],
            ArtifactRejectionPolicy: "none",
            ArtifactRemovalMethod: "none",
            ConfirmedIcaExcluded: [],
            FilterLowHz: null,
            FilterHighHz: null,
            NotchHz: null,
            CursorModeLabel: "全段查表",
            LinkStatusLabel: "未联动",
            MontageDisplayNames: names);

        var state = ReviewExecutionSnapshotDiff.BuildState(snap, current);

        Assert.False(state.HasDrift);
        Assert.Equal("ok", state.StatusLevel);
        Assert.Equal("POP默认通道配置 平均参考", state.DataInputRows.Single(r => r.Label == "参考方式").Value);
        Assert.Equal("AVG", state.KpiChannelsSubtext);
        Assert.DoesNotContain(state.DataInputRows, r => r.Value.Contains("analysis-montage-", StringComparison.OrdinalIgnoreCase));
    }
}
