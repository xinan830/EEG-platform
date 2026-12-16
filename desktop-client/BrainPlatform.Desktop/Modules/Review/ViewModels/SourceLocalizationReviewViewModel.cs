using System.Collections.ObjectModel;
using System.Globalization;
using System.Text;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Views.SourceLocalization;
using BrainPlatform.Desktop.Shared.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record SourceLocValueOption(double Value, string Label);
public sealed record SourceLocIntOption(int Value, string Label);
public sealed record SourceLocFrameOption(int Index, string Label, bool Available);

public sealed class SourceLocalizationReviewViewModel : ObservableObject
{
    public const string TemplateNoticeConstant = "标准模板估计，非个体 MRI 定位";

    private SourceLocalizationGateResponse? gateStatus;
    private SourceLocalizationResponse? latestResponse;
    private SourceSurfaceGeometry? surfaceGeometry;
    private string? rawCortexJson;
    private double selectedIntervalSeconds = 20.0d;
    private int selectedMaxTimePoints = 12;
    private double selectedSnr = 3.0d;
    private int selectedFrameIndex = -1;
    private bool isStale;
    private bool isDetailsExpanded;
    private long exportGeneration;
    private string statusText = "等待检查标准模板源定位门禁…";
    private string gateReasonText = "标准模板源定位尚未运行。";
    private string compatibilityError = string.Empty;
    private string metadataSummaryText = string.Empty;
    private string provenanceSummaryText = string.Empty;
    private string selectedReferenceDisplay = "--";
    private string effectiveSolverReferenceDisplay = "平均参考投影 (CAR)";
    private string methodUnitSummary = "sLORETA · 无量纲标准化分数（非物理电流单位）";
    private string cleanCoverageText = "--";
    private string peakSummaryText = "--";
    private string compactPeakText = "--";
    private string compactReferenceText = "--";
    private string compactCoverageText = "--";
    private string compactMethodText = "sLORETA (无量纲)";

    public IReadOnlyList<SourceLocValueOption> IntervalOptions { get; } =
    [
        new(10.0d, "10 秒区间"),
        new(20.0d, "20 秒区间"),
        new(30.0d, "30 秒区间"),
        new(60.0d, "60 秒区间"),
    ];
    public IReadOnlyList<SourceLocIntOption> TimePointOptions { get; } =
    [
        new(6, "6 帧"),
        new(12, "12 帧"),
        new(20, "20 帧"),
    ];
    public IReadOnlyList<SourceLocValueOption> SnrOptions { get; } = [new(3.0d, "SNR 3.0 (冻结)")];
    public ObservableCollection<SourceLocFrameOption> FrameOptions { get; } = [new(-1, "平均活动 (全时段有效样本)", true)];

    public double SelectedIntervalSeconds { get => selectedIntervalSeconds; set => SetProperty(ref selectedIntervalSeconds, value); }
    public int SelectedMaxTimePoints { get => selectedMaxTimePoints; set => SetProperty(ref selectedMaxTimePoints, value); }
    public double SelectedSnr { get => selectedSnr; set => SetProperty(ref selectedSnr, value); }
    public int SelectedFrameIndex
    {
        get => selectedFrameIndex;
        set
        {
            if (SetProperty(ref selectedFrameIndex, value))
            {
                UpdateSelectedFrameMetrics();
                RaisePropertyChanged(nameof(SelectedFrameOption));
                RaisePropertyChanged(nameof(CanExportImage));
            }
        }
    }
    public SourceLocFrameOption? SelectedFrameOption
    {
        get => FrameOptions.FirstOrDefault(o => o.Index == selectedFrameIndex) ?? FrameOptions.FirstOrDefault();
        set { if (value is not null) SelectedFrameIndex = value.Index; }
    }
    public bool IsDetailsExpanded { get => isDetailsExpanded; set => SetProperty(ref isDetailsExpanded, value); }

    public SourceLocalizationGateResponse? GateStatus => gateStatus;
    public SourceLocalizationResponse? LatestResponse => latestResponse;
    public SourceSurfaceGeometry? SurfaceGeometry => surfaceGeometry;
    public string? RawCortexJson => rawCortexJson;
    public long ExportGeneration => Volatile.Read(ref exportGeneration);

    public bool HasData => latestResponse is { Available: true, Provenance: not null } && string.IsNullOrEmpty(compatibilityError);
    public bool IsGateBlocked => gateStatus is { Available: false } || !string.IsNullOrEmpty(compatibilityError);
    public bool IsStale => isStale;
    public bool IsSelectedFrameGap =>
        latestResponse is { Available: true } &&
        selectedFrameIndex >= 0 &&
        selectedFrameIndex < latestResponse.Frames.Count &&
        !latestResponse.Frames[selectedFrameIndex].Available;
    public bool CanExport => HasData && !isStale;
    public bool CanExportImage => CanExport && !IsSelectedFrameGap;
    public bool HasWarnings => latestResponse?.Warnings is { Count: > 0 };
    public string WarningsText => latestResponse?.Warnings is { Count: > 0 } w ? string.Join("；", w) : string.Empty;
    public string CompactWarningBadgeText => latestResponse?.Warnings is { Count: > 0 } w ? $"⚠ {w.Count} 项提示" : string.Empty;
    public string TemplateBoundaryNotice => TemplateNoticeConstant;

    public string StatusText { get => statusText; private set => SetProperty(ref statusText, value); }
    public string GateReasonText { get => gateReasonText; private set => SetProperty(ref gateReasonText, value); }
    public string CompatibilityError { get => compatibilityError; private set => SetProperty(ref compatibilityError, value); }
    public string MetadataSummaryText { get => metadataSummaryText; private set => SetProperty(ref metadataSummaryText, value); }
    public string ProvenanceSummaryText { get => provenanceSummaryText; private set => SetProperty(ref provenanceSummaryText, value); }
    public string SelectedReferenceDisplay { get => selectedReferenceDisplay; private set => SetProperty(ref selectedReferenceDisplay, value); }
    public string EffectiveSolverReferenceDisplay { get => effectiveSolverReferenceDisplay; private set => SetProperty(ref effectiveSolverReferenceDisplay, value); }
    public string MethodUnitSummary { get => methodUnitSummary; private set => SetProperty(ref methodUnitSummary, value); }
    public string CleanCoverageText { get => cleanCoverageText; private set => SetProperty(ref cleanCoverageText, value); }
    public string PeakSummaryText { get => peakSummaryText; private set => SetProperty(ref peakSummaryText, value); }
    public string CompactPeakText { get => compactPeakText; private set => SetProperty(ref compactPeakText, value); }
    public string CompactReferenceText { get => compactReferenceText; private set => SetProperty(ref compactReferenceText, value); }
    public string CompactCoverageText { get => compactCoverageText; private set => SetProperty(ref compactCoverageText, value); }
    public string CompactMethodText { get => compactMethodText; private set => SetProperty(ref compactMethodText, value); }

    public void SetLoadingStatus(string message) => StatusText = message;

    public void MarkStale(string message)
    {
        isStale = true;
        Interlocked.Increment(ref exportGeneration);
        StatusText = message;
        RaiseStateFlags();
    }

    internal void MarkCurrent(string message = "sLORETA 就绪")
    {
        isStale = false;
        StatusText = message;
        RaiseStateFlags();
    }

    public void ApplyGateStatus(SourceLocalizationGateResponse gate)
    {
        gateStatus = gate;
        if (!gate.Available)
        {
            latestResponse = null;
            isStale = false;
            Interlocked.Increment(ref exportGeneration);
            CompatibilityError = string.Empty;
            StatusText = "门禁未开放";
            GateReasonText = $"{gate.Message}（{gate.Code}）";
            MetadataSummaryText = $"门禁状态：{gate.Code} · 禁止联网下载";
            ProvenanceSummaryText = $"{gate.BoundaryNotice} | 门禁 {gate.GateVersion}";
            ResetMetrics();
        }
        else
        {
            GateReasonText = string.Empty;
            StatusText = "门禁已通过，等待计算…";
        }
        RaisePropertyChanged(nameof(GateStatus));
        RaisePropertyChanged(nameof(LatestResponse));
        RaisePropertyChanged(nameof(HasWarnings));
        RaisePropertyChanged(nameof(WarningsText));
        RaisePropertyChanged(nameof(CompactWarningBadgeText));
        RaiseStateFlags();
    }

    public void ApplyResponse(
        SourceLocalizationResponse response,
        SourceSurfaceGeometry? surface,
        string? expectedRecordingId = null,
        string? expectedMontageId = null,
        string? rawCortexJsonPayload = null)
    {
        surfaceGeometry = surface;
        if (!string.IsNullOrWhiteSpace(rawCortexJsonPayload))
            rawCortexJson = rawCortexJsonPayload;
        isStale = false;
        Interlocked.Increment(ref exportGeneration);

        if (!response.Available || response.Provenance is null)
        {
            latestResponse = null;
            CompatibilityError = string.Empty;
            StatusText = "不可用";
            GateReasonText = $"{response.Message}（{response.Code}）";
            MetadataSummaryText = string.Empty;
            ProvenanceSummaryText = string.Empty;
            ResetMetrics();
        }
        else
        {
            var (ok, reason) = SourceSurfaceCompatibility.ValidateResponse(
                surface, response, expectedRecordingId, expectedMontageId);
            if (ok && !SourceSurfaceCompatibility.HasValidFramePayload(response))
            {
                ok = false;
                reason = "源定位帧或汇总数据不完整，禁止显示和导出。";
            }
            CompatibilityError = ok ? string.Empty : reason;
            if (!ok)
            {
                latestResponse = null;
                StatusText = "表面或结果身份不兼容";
                GateReasonText = reason;
                MetadataSummaryText = string.Empty;
                ProvenanceSummaryText = string.Empty;
                ResetMetrics();
            }
            else
            {
                gateStatus = null;
                latestResponse = response;
                var p = response.Provenance;
                SelectedReferenceDisplay = ResearchDisplayFormatter.FormatReference(p.SelectedRecordingReference);
                EffectiveSolverReferenceDisplay = "平均参考投影 (average_reference_projection)";
                var remText = p.ArtifactRemovalApplied ? p.ArtifactRemovalMethod : "未应用去伪迹";
                MethodUnitSummary = $"{p.Method} · {p.Unit} · 滤波 {p.LowHz:F1}–{p.HighHz:F1} Hz · 去伪迹：{remText}";
                CleanCoverageText = $"{p.CleanSampleRatio * 100.0:F1}% ({response.Frames.Count(f => f.Available)}/{response.Frames.Count} 帧可用)";
                CompactReferenceText = $"{SelectedReferenceDisplay} → 平均参考 (CAR)";
                CompactCoverageText = $"{p.CleanSampleRatio * 100.0:F0}% · {response.Frames.Count(f => f.Available)}/{response.Frames.Count} 帧";
                CompactMethodText = $"sLORETA (无量纲) · {p.LowHz:F0}–{p.HighHz:F0} Hz";
                MetadataSummaryText =
                    $"{p.EffectiveChannels.Count} 导 | {p.EffectiveStartSeconds:F1}–{p.EffectiveEndSeconds:F1}s | " +
                    $"采样 {p.EffectiveSfreqHz:F0} Hz (目标 {p.OriginalSfreqHz:F0}→{p.EffectiveSfreqHz:F0}) | " +
                    $"参考：{SelectedReferenceDisplay} → 平均参考投影";
                ProvenanceSummaryText =
                    $"模型 {p.ModelId} ({p.ModelVersion}) · 表面 {p.SurfaceId} · {p.VertexMappingId} · " +
                    $"MNE {p.MneVersion} · 协方差 {p.NoiseCovSource} · {TemplateNoticeConstant}";
                GateReasonText = string.Empty;
                StatusText = "模板源定位就绪";
                RebuildFrameOptions(response.Frames);
                UpdateSelectedFrameMetrics();
            }
        }

        RaisePropertyChanged(nameof(GateStatus));
        RaisePropertyChanged(nameof(LatestResponse));
        RaisePropertyChanged(nameof(SurfaceGeometry));
        RaisePropertyChanged(nameof(RawCortexJson));
        RaisePropertyChanged(nameof(HasWarnings));
        RaisePropertyChanged(nameof(WarningsText));
        RaisePropertyChanged(nameof(CompactWarningBadgeText));
        RaiseStateFlags();
    }

    public void Clear(string message)
    {
        latestResponse = null;
        isStale = false;
        Interlocked.Increment(ref exportGeneration);
        CompatibilityError = string.Empty;
        StatusText = message;
        GateReasonText = message;
        MetadataSummaryText = string.Empty;
        ProvenanceSummaryText = string.Empty;
        ResetMetrics();
        RaisePropertyChanged(nameof(LatestResponse));
        RaisePropertyChanged(nameof(HasWarnings));
        RaisePropertyChanged(nameof(WarningsText));
        RaisePropertyChanged(nameof(CompactWarningBadgeText));
        RaiseStateFlags();
    }

    public bool TryCreateExportSnapshot(out SourceLocalizationExportSnapshot? snapshot, bool requireNonGapFrame = false)
    {
        snapshot = null;
        if (!CanExport || latestResponse is not { Provenance: { } p } resp) return false;
        if (requireNonGapFrame && IsSelectedFrameGap) return false;

        string frameLabel = "summary";
        double? targetTime = null;
        double? actualTime = null;
        bool frameAvail = true;
        string? b64 = resp.SummaryValuesF32B64;

        if (selectedFrameIndex >= 0 && selectedFrameIndex < resp.Frames.Count)
        {
            var f = resp.Frames[selectedFrameIndex];
            frameAvail = f.Available;
            targetTime = f.TimeSeconds;
            actualTime = f.ActualTimeSeconds ?? f.TimeSeconds;
            frameLabel = f.Available ? $"frame_{selectedFrameIndex}_{actualTime:F3}s" : $"frame_{selectedFrameIndex}_gap";
            b64 = f.ValuesF32B64;
        }
        if (requireNonGapFrame && (!frameAvail || string.IsNullOrWhiteSpace(b64))) return false;

        var colorMax = SourceLocalizationExporter.ComputeScaleMax(b64);
        var filterSummary = $"band={p.LowHz:F1}-{p.HighHz:F1}Hz,notch={p.NotchHz?.ToString("F1", CultureInfo.InvariantCulture) ?? "none"}Hz,orig_sfreq={p.OriginalSfreqHz:F2}Hz,eff_sfreq={p.EffectiveSfreqHz:F2}Hz";
        snapshot = new SourceLocalizationExportSnapshot(
            ExportGeneration,
            resp.RecordingId,
            resp.RequestId ?? string.Empty,
            resp.StartSeconds,
            resp.EndSeconds,
            selectedFrameIndex,
            frameLabel,
            targetTime,
            actualTime,
            frameAvail,
            colorMax,
            p.SelectedRecordingReference,
            p.EffectiveSolverReference,
            filterSummary,
            JsonSerializer.Serialize(p),
            resp);
        return true;
    }

    public string BuildCsvContent(SourceLocalizationExportSnapshot snapshot) =>
        SourceLocalizationExporter.BuildCsvContent(snapshot, TemplateNoticeConstant);

    public string BuildPngSidecarText(SourceLocalizationExportSnapshot snapshot) =>
        SourceLocalizationExporter.BuildPngSidecarText(snapshot, TemplateNoticeConstant);

    private void UpdateSelectedFrameMetrics()
    {
        if (latestResponse is not { Available: true } resp)
        {
            PeakSummaryText = "--";
            CompactPeakText = "--";
            return;
        }
        if (selectedFrameIndex >= 0 && selectedFrameIndex < resp.Frames.Count)
        {
            var f = resp.Frames[selectedFrameIndex];
            if (!f.Available)
            {
                PeakSummaryText = $"当前时刻 {f.TimeSeconds:F2} s 位于坏段/非有限间隙（不可用，无有效峰值）";
                CompactPeakText = "间隙帧 (不可用)";
                return;
            }
            var tDisp = f.ActualTimeSeconds ?? f.TimeSeconds;
            var posDisp = f.PeakPositionMm is { Count: 3 } pos
                ? $" · MRI ({pos[0]:F1}, {pos[1]:F1}, {pos[2]:F1}) mm"
                : string.Empty;
            PeakSummaryText = $"单帧峰值 ({tDisp:F3} s)：{f.PeakHemi?.ToUpperInvariant()} #{f.PeakVertexIndex} · 分数 {f.PeakValue ?? 0:F3}{posDisp}";
            CompactPeakText = $"{f.PeakHemi?.ToUpperInvariant()} #{f.PeakVertexIndex} · {f.PeakValue ?? 0:F2} ({tDisp:F2}s)";
            return;
        }
        PeakSummaryText = resp.PeakHemi is not null && resp.PeakVertexIndex.HasValue && resp.PeakValue.HasValue
            ? $"汇总峰值 (全时段有效样本均值)：{resp.PeakHemi.ToUpperInvariant()} #{resp.PeakVertexIndex} · 分数 {resp.PeakValue:F3} · 距估计峰皮层扩散 {resp.SpatialDispersionMm ?? 0:F1} mm"
            : "--";
        CompactPeakText = resp.PeakHemi is not null && resp.PeakVertexIndex.HasValue && resp.PeakValue.HasValue
            ? $"{resp.PeakHemi.ToUpperInvariant()} #{resp.PeakVertexIndex} · {resp.PeakValue:F2}"
            : "--";
    }

    private void RebuildFrameOptions(IReadOnlyList<SourceLocalizationFrameDto> frames)
    {
        FrameOptions.Clear();
        FrameOptions.Add(new(-1, "平均活动 (全时段有效样本)", true));
        for (var i = 0; i < frames.Count; i++)
        {
            var f = frames[i];
            var tVal = f.ActualTimeSeconds ?? f.TimeSeconds;
            var label = f.Available ? $"{tVal:F2} s" : $"{f.TimeSeconds:F2} s (间隙)";
            FrameOptions.Add(new(i, label, f.Available));
        }
        SelectedFrameIndex = -1;
        RaisePropertyChanged(nameof(SelectedFrameOption));
    }

    private void ResetMetrics()
    {
        SelectedReferenceDisplay = "--";
        CleanCoverageText = "--";
        PeakSummaryText = "--";
        CompactPeakText = "--";
        CompactReferenceText = "--";
        CompactCoverageText = "--";
        CompactMethodText = "sLORETA (无量纲)";
        FrameOptions.Clear();
        FrameOptions.Add(new(-1, "平均活动 (全时段有效样本)", true));
        SelectedFrameIndex = -1;
        RaisePropertyChanged(nameof(SelectedFrameOption));
    }

    private void RaiseStateFlags()
    {
        RaisePropertyChanged(nameof(HasData));
        RaisePropertyChanged(nameof(IsGateBlocked));
        RaisePropertyChanged(nameof(IsStale));
        RaisePropertyChanged(nameof(IsSelectedFrameGap));
        RaisePropertyChanged(nameof(CanExport));
        RaisePropertyChanged(nameof(CanExportImage));
    }
}
