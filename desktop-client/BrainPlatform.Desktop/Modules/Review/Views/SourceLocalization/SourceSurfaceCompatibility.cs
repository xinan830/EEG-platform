using System.IO;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Views.SourceLocalization;

public sealed record SourceSurfaceGeometry(
    string ModelId,
    string CoordinateFrame,
    int VertexCount,
    int LhVertexCount,
    int RhVertexCount,
    float[] Vertices,
    float[] Sulc,
    string NpzSha256 = "");

public static class SourceSurfaceCompatibility
{
    public const string RequiredSurfaceId = "fsaverage-ico5-pial-gnm";
    public const string RequiredVertexMappingId = "fsaverage-ico5-lh-rh-vertno-v1";
    public const string RequiredDisplaySurfaceSha256 = "7b5440bcc850a97af630fd21abff091b5fb550a0d315a68c6836199964453828";
    public const string RequiredAlgorithmVersion = "source-localization-v2-full-window-summary";
    public const string RequiredDisplayMeshId = "fsaverage-ico6-pial-gnm";
    public const string RequiredDisplayMeshVersion = "v2";
    public const string RequiredDisplayMappingId = "fsaverage-ico5-to-ico6-pial-barycentric-v1";
    public const string RequiredDisplayMappingAssetSha256 = "0e5bcb1f6d234fcebbb4b35445801e878027a8569a602fc62e65d16da145d743";
    public const string RequiredDisplayCoordinateFrame = "gnm_native";
    public const string RequiredResultCoordinateFrame = "fsaverage_mri";
    public const string RequiredMethod = "sLORETA";
    public const string RequiredDisplayContract = "template-source-full-window-f32-v1";
    public const string RequiredModelId = "fsaverage-ico5-bem3-sloreta-v1";
    public const string RequiredUnit = "sLORETA (dimensionless standardized score)";
    public const string RequiredEffectiveSolverReference = "average_reference_projection";
    public const int ExpectedTotalVertices = 20484;
    public const int ExpectedHemiVertices = 10242;

    public static (bool IsCompatible, string Reason) Validate(
        SourceSurfaceGeometry? surface,
        SourceLocalizationProvenanceDto? provenance,
        string? expectedMontageId = null)
    {
        if (surface is null)
            return (false, "尚未加载 fsaverage 皮层显示表面，禁止着色。");
        if (surface.ModelId.Contains("allen", StringComparison.OrdinalIgnoreCase))
            return (false, "禁止将 fsaverage 源定位结果映射到 Allen 解剖表面。");
        if (!string.Equals(surface.ModelId, RequiredSurfaceId, StringComparison.Ordinal))
            return (false, $"显示表面模型不兼容：{surface.ModelId}（要求 {RequiredSurfaceId}）。");
        if (!string.Equals(surface.CoordinateFrame, RequiredDisplayCoordinateFrame, StringComparison.Ordinal))
            return (false, $"显示表面坐标系不受支持：{surface.CoordinateFrame}（要求 {RequiredDisplayCoordinateFrame}）。");
        if (surface.VertexCount != ExpectedTotalVertices ||
            surface.LhVertexCount != ExpectedHemiVertices ||
            surface.RhVertexCount != ExpectedHemiVertices ||
            surface.Vertices.Length != ExpectedTotalVertices * 3)
        {
            return (false, $"显示表面顶点数不匹配（{surface.VertexCount}），要求 {ExpectedTotalVertices}。");
        }
        if (!string.Equals(surface.NpzSha256, RequiredDisplaySurfaceSha256, StringComparison.OrdinalIgnoreCase))
            return (false, "显示表面资产摘要 (npz_sha256) 与批准基线不匹配，禁止着色。");

        if (provenance is null)
            return (false, "缺少源定位溯源元数据，无法核验表面兼容性。");
        if (!string.Equals(provenance.DisplayContract, RequiredDisplayContract, StringComparison.Ordinal))
            return (false, $"源定位显示契约不兼容（后端：{provenance.DisplayContract ?? "未声明"}）。");
        if (!string.Equals(provenance.AlgorithmVersion, RequiredAlgorithmVersion, StringComparison.Ordinal))
            return (false, $"源定位算法版本不兼容：{provenance.AlgorithmVersion}（要求 {RequiredAlgorithmVersion}）。");
        if (!string.Equals(provenance.ModelId, RequiredModelId, StringComparison.Ordinal))
            return (false, $"源定位模型 ID 不匹配：{provenance.ModelId}。");
        if (!string.Equals(provenance.Method, RequiredMethod, StringComparison.Ordinal))
            return (false, $"源定位方法不匹配：{provenance.Method}（要求 {RequiredMethod}）。");
        if (!string.Equals(provenance.Unit, RequiredUnit, StringComparison.Ordinal))
            return (false, $"源定位量纲声明不匹配：{provenance.Unit}。");
        if (!string.Equals(provenance.EffectiveSolverReference, RequiredEffectiveSolverReference, StringComparison.Ordinal))
            return (false, $"求解器参考约束不匹配：{provenance.EffectiveSolverReference}。");
        if (!string.Equals(provenance.SurfaceId, RequiredSurfaceId, StringComparison.Ordinal))
            return (false, $"结果目标表面不匹配：{provenance.SurfaceId}。");
        if (!string.Equals(provenance.VertexMappingId, RequiredVertexMappingId, StringComparison.Ordinal))
            return (false, $"顶点映射标识不匹配：{provenance.VertexMappingId}。");
        if (!string.Equals(provenance.DisplaySurfaceSha256, surface.NpzSha256, StringComparison.OrdinalIgnoreCase))
            return (false, "结果绑定的显示表面 SHA-256 与当前加载表面不一致。");
        if (!string.Equals(provenance.DisplayMeshId, RequiredDisplayMeshId, StringComparison.Ordinal) ||
            !string.Equals(provenance.DisplayMeshVersion, RequiredDisplayMeshVersion, StringComparison.Ordinal) ||
            !string.Equals(provenance.DisplayMappingId, RequiredDisplayMappingId, StringComparison.Ordinal) ||
            !string.Equals(provenance.DisplayMappingAssetSha256, RequiredDisplayMappingAssetSha256, StringComparison.OrdinalIgnoreCase))
            return (false, "结果绑定的 ico-6 显示网格或 ico-5→ico-6 映射身份不匹配。");
        if (!string.Equals(provenance.CoordinateFrame, RequiredResultCoordinateFrame, StringComparison.Ordinal))
            return (false, $"结果坐标系不匹配：{provenance.CoordinateFrame}（要求 {RequiredResultCoordinateFrame}）。");
        if (provenance.LhVertexCount != ExpectedHemiVertices || provenance.RhVertexCount != ExpectedHemiVertices)
            return (false, "结果左右半球顶点数与 fsaverage ico-5 不一致。");
        if (!string.IsNullOrWhiteSpace(expectedMontageId) &&
            !string.Equals(provenance.SelectedMontageId, expectedMontageId, StringComparison.Ordinal))
            return (false, $"结果导联快照 ({provenance.SelectedMontageId}) 与当前请求 ({expectedMontageId}) 不一致。");

        return (true, string.Empty);
    }

    public static (bool IsCompatible, string Reason) ValidateResponse(
        SourceSurfaceGeometry? surface,
        SourceLocalizationResponse? response,
        string? expectedRecordingId = null,
        string? expectedMontageId = null)
    {
        if (response is null || !response.Available)
            return (false, response?.Message ?? "源定位结果不可用。");
        if (!string.IsNullOrWhiteSpace(expectedRecordingId) &&
            !string.Equals(response.RecordingId, expectedRecordingId, StringComparison.Ordinal))
            return (false, "响应录音 ID 与当前打开录音不一致。");
        return Validate(surface, response.Provenance, expectedMontageId);
    }

    public static bool HasValidFramePayload(SourceLocalizationResponse response)
    {
        return response.Frames is { Count: > 0 and <= 25 }
            && ValidScores(response.SummaryValuesF32B64)
            && (response.SummaryRmsValuesF32B64 is null || ValidScores(response.SummaryRmsValuesF32B64))
            && (response.SummaryMeanValuesF32B64 is null || ValidScores(response.SummaryMeanValuesF32B64))
            && response.Frames.All(frame => frame.Available
                ? ValidScores(frame.ValuesF32B64)
                : frame.ValuesF32B64 is null);
    }

    private static bool ValidScores(string? values) =>
        values is not null
        && SourceCortexCanvasControl.TryDecodeScores(values, ExpectedTotalVertices, out _, out _);

    public static SourceSurfaceGeometry ParseFromCortexJson(string json)
    {
        using var doc = JsonDocument.Parse(json);
        var root = doc.RootElement;
        var modelId = root.GetProperty("model_id").GetString() ?? string.Empty;
        var coordFrame = root.GetProperty("target_coordinate_frame").GetString() ?? string.Empty;
        var vertexCount = root.GetProperty("vertex_count").GetInt32();
        var lhCount = root.GetProperty("lh_vertex_count").GetInt32();
        var rhCount = root.GetProperty("rh_vertex_count").GetInt32();
        var npzSha256 = root.TryGetProperty("npz_sha256", out var shaProp) ? (shaProp.GetString() ?? string.Empty) : string.Empty;
        var vertsBytes = Convert.FromBase64String(root.GetProperty("vertices_f32_b64").GetString() ?? string.Empty);
        var sulcBytes = Convert.FromBase64String(root.GetProperty("sulc_f32_b64").GetString() ?? string.Empty);

        if (vertsBytes.Length != vertexCount * 3 * 4)
            throw new InvalidDataException($"皮层顶点字节长度无效：{vertsBytes.Length}");
        var vertices = new float[vertsBytes.Length / 4];
        Buffer.BlockCopy(vertsBytes, 0, vertices, 0, vertsBytes.Length);
        foreach (var v in vertices)
        {
            if (!float.IsFinite(v))
                throw new InvalidDataException("皮层顶点坐标包含非有限数值。");
        }
        var sulc = new float[sulcBytes.Length / 4];
        Buffer.BlockCopy(sulcBytes, 0, sulc, 0, sulcBytes.Length);

        return new SourceSurfaceGeometry(modelId, coordFrame, vertexCount, lhCount, rhCount, vertices, sulc, npzSha256);
    }
}
