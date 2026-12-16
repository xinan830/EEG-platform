using System.Globalization;
using System.Text;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record SourceLocalizationExportSnapshot(
    long ExportGeneration,
    string RecordingId,
    string RequestId,
    double StartSeconds,
    double EndSeconds,
    int SelectedFrameIndex,
    string SelectedFrameLabel,
    double? FrameTargetTimeSeconds,
    double? FrameActualTimeSeconds,
    bool IsSelectedFrameAvailable,
    double ColorScaleMax,
    string SelectedRecordingReference,
    string EffectiveSolverReference,
    string FilterAndResampleSummary,
    string ProvenanceJson,
    SourceLocalizationResponse Response);

public static class SourceLocalizationExporter
{
    public static double ComputeScaleMax(string? b64)
    {
        if (string.IsNullOrWhiteSpace(b64)) return 0.0;
        var bytes = Convert.FromBase64String(b64);
        var arr = new float[bytes.Length / 4];
        Buffer.BlockCopy(bytes, 0, arr, 0, bytes.Length);
        var max = 1e-6;
        foreach (var v in arr)
            if (float.IsFinite(v) && v > max) max = v;
        return max;
    }

    public static string BuildCsvContent(SourceLocalizationExportSnapshot snapshot, string boundaryNotice)
    {
        var resp = snapshot.Response;
        var p = resp.Provenance!;
        var sb = new StringBuilder();
        sb.AppendLine($"# boundary_notice={boundaryNotice}");
        sb.AppendLine($"# recording_id={snapshot.RecordingId},request_id={snapshot.RequestId},start_s={snapshot.StartSeconds.ToString("G17", CultureInfo.InvariantCulture)},end_s={snapshot.EndSeconds.ToString("G17", CultureInfo.InvariantCulture)}");
        sb.AppendLine($"# selected_frame={snapshot.SelectedFrameIndex},selected_frame_label={snapshot.SelectedFrameLabel},color_scale_max={snapshot.ColorScaleMax.ToString("G17", CultureInfo.InvariantCulture)}");
        sb.AppendLine($"# filter_and_resample={snapshot.FilterAndResampleSummary}");
        sb.AppendLine($"# algorithm_version={p.AlgorithmVersion},model_id={p.ModelId},method={p.Method},unit={p.Unit}");
        sb.AppendLine($"# selected_recording_reference={p.SelectedRecordingReference},effective_solver_reference={p.EffectiveSolverReference}");
        sb.AppendLine($"# solver_surface_id={p.SurfaceId},solver_vertex_mapping_id={p.VertexMappingId},solver_surface_sha256={p.DisplaySurfaceSha256}");
        sb.AppendLine($"# display_mesh={p.DisplayMeshId}/{p.DisplayMeshVersion},display_mapping_id={p.DisplayMappingId},display_mapping_asset_sha256={p.DisplayMappingAssetSha256}");
        sb.AppendLine($"# source_recording_sha256={p.SourceRecordingSha256},backend_implementation_version={p.BackendImplementationVersion}");
        sb.AppendLine($"# preprocessing_strategy={p.PreprocessingStrategy},clean_sample_ratio={p.CleanSampleRatio.ToString("G17", CultureInfo.InvariantCulture)}");
        sb.AppendLine($"# provenance_json={snapshot.ProvenanceJson}");
        sb.AppendLine("frame_index,target_time_s,actual_time_s,sample_index,available,reason,peak_hemi,peak_vertex_index,peak_value");
        for (var i = 0; i < resp.Frames.Count; i++)
        {
            var f = resp.Frames[i];
            var valText = f.Available && f.PeakValue.HasValue ? f.PeakValue.Value.ToString("G17", CultureInfo.InvariantCulture) : string.Empty;
            var vertText = f.Available && f.PeakVertexIndex.HasValue ? f.PeakVertexIndex.Value.ToString(CultureInfo.InvariantCulture) : string.Empty;
            var hemiText = f.Available ? (f.PeakHemi ?? string.Empty) : string.Empty;
            var actualText = f.Available && f.ActualTimeSeconds.HasValue ? f.ActualTimeSeconds.Value.ToString("G17", CultureInfo.InvariantCulture) : string.Empty;
            sb.AppendLine(string.Join(",",
                i.ToString(CultureInfo.InvariantCulture),
                f.TimeSeconds.ToString("G17", CultureInfo.InvariantCulture),
                actualText,
                f.SampleIndex.ToString(CultureInfo.InvariantCulture),
                f.Available ? "true" : "false",
                f.Reason ?? string.Empty,
                hemiText,
                vertText,
                valText));
        }
        return sb.ToString();
    }

    public static string BuildPngSidecarText(SourceLocalizationExportSnapshot snapshot, string boundaryNotice)
    {
        var p = snapshot.Response.Provenance!;
        return string.Join(Environment.NewLine,
            $"Notice: {boundaryNotice}",
            $"RecordingId: {snapshot.RecordingId}",
            $"RequestId: {snapshot.RequestId}",
            $"TimeRange: {snapshot.StartSeconds:F3} - {snapshot.EndSeconds:F3} s",
            $"SelectedFrameIndex: {snapshot.SelectedFrameIndex} ({snapshot.SelectedFrameLabel})",
            $"FrameTargetTimeSeconds: {(snapshot.FrameTargetTimeSeconds.HasValue ? snapshot.FrameTargetTimeSeconds.Value.ToString("F6", CultureInfo.InvariantCulture) : "summary")}",
            $"FrameActualTimeSeconds: {(snapshot.FrameActualTimeSeconds.HasValue ? snapshot.FrameActualTimeSeconds.Value.ToString("F6", CultureInfo.InvariantCulture) : "summary")}",
            $"Method: {p.Method} ({p.Unit})",
            $"SelectedRecordingReference: {snapshot.SelectedRecordingReference}",
            $"EffectiveSolverReference: {snapshot.EffectiveSolverReference}",
            $"FilterAndResample: {snapshot.FilterAndResampleSummary}",
            $"ColorScaleMaxPerFrame: {snapshot.ColorScaleMax.ToString("G9", CultureInfo.InvariantCulture)}",
            $"SolverSurface: {p.SurfaceId} / {p.VertexMappingId} / {p.DisplaySurfaceSha256}",
            $"DisplayMesh: {p.DisplayMeshId} / {p.DisplayMeshVersion}",
            $"DisplayMapping: {p.DisplayMappingId} / {p.DisplayMappingAssetSha256}",
            $"Model: {p.ModelId} ({p.ModelVersion}) / MNE {p.MneVersion}",
            $"SourceRecordingSha256: {p.SourceRecordingSha256 ?? "unavailable"}",
            $"BackendImplementationVersion: {p.BackendImplementationVersion}",
            $"PreprocessingStrategy: {p.PreprocessingStrategy}",
            $"CleanSampleRatio: {p.CleanSampleRatio:F4}",
            $"AssetManifestSha256: {p.AssetManifestSha256}",
            $"ProvenanceJson: {snapshot.ProvenanceJson}");
    }
}
