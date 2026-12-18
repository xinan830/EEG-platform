using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record IndividualSourceRequest(
    [property: JsonPropertyName("analysis")] SourceLocalizationRequest Analysis,
    [property: JsonPropertyName("mri_sha256")] string MriSha256,
    [property: JsonPropertyName("preprocessing_identity")] string PreprocessingIdentity,
    [property: JsonPropertyName("montage_snapshot_sha256")] string MontageSnapshotSha256);

public sealed record IndividualPeak(
    [property: JsonPropertyName("position_mm")] double[] PositionMm,
    [property: JsonPropertyName("hemi")] string Hemi,
    [property: JsonPropertyName("vertex")] int Vertex,
    [property: JsonPropertyName("value")] double Value,
    [property: JsonPropertyName("time_s")] double? TimeSeconds);

public sealed record IndividualSourceResponse(
    [property: JsonPropertyName("algorithm")] string Algorithm,
    [property: JsonPropertyName("coordinate_frame")] string CoordinateFrame,
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("mri_sha256")] string MriSha256,
    [property: JsonPropertyName("manifest_sha256")] string ManifestSha256,
    [property: JsonPropertyName("preprocessing_identity")] string PreprocessingIdentity,
    [property: JsonPropertyName("montage_snapshot_sha256")] string MontageSnapshotSha256,
    [property: JsonPropertyName("analysis")] SourceLocalizationRequest Analysis,
    [property: JsonPropertyName("rms")] IndividualPeak Rms,
    [property: JsonPropertyName("mean")] IndividualPeak Mean,
    [property: JsonPropertyName("frames")] IndividualPeak?[] Frames,
    [property: JsonPropertyName("channels")] string[] Channels,
    [property: JsonPropertyName("sfreq_hz")] double SfreqHz,
    [property: JsonPropertyName("sample_count")] int SampleCount,
    [property: JsonPropertyName("unit")] string Unit,
    [property: JsonPropertyName("reference")] string Reference);
