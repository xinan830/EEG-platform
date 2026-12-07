using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record ArtifactReferenceChannel(
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("unit")] string Unit,
    [property: JsonPropertyName("source_key")] string SourceKey = "",
    [property: JsonPropertyName("source_column")] int SourceColumn = 0,
    [property: JsonPropertyName("primary_type")] string PrimaryType = "unconfirmed",
    [property: JsonPropertyName("site")] string? Site = null,
    [property: JsonPropertyName("secondary_uses")] IReadOnlyList<string>? SecondaryUses = null,
    [property: JsonPropertyName("identity_source")] string IdentitySource = "unconfirmed");

public sealed record ArtifactReferenceCatalogue(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("sampling_rate_hz")] double SamplingRateHz,
    [property: JsonPropertyName("sample_count")] long SampleCount,
    [property: JsonPropertyName("channels")] IReadOnlyList<ArtifactReferenceChannel> Channels,
    [property: JsonPropertyName("source_sha256")] string SourceSha256 = "",
    [property: JsonPropertyName("role_fingerprint")] string? RoleFingerprint = null,
    [property: JsonPropertyName("default_eog_channels")] IReadOnlyList<string>? DefaultEogChannels = null,
    [property: JsonPropertyName("default_eog_source")] string? DefaultEogSource = null,
    [property: JsonPropertyName("default_ecg_channels")] IReadOnlyList<string>? DefaultEcgChannels = null);

public sealed record ChannelIdentitySelection(
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("primary_type")] string PrimaryType,
    [property: JsonPropertyName("site")] string? Site = null,
    [property: JsonPropertyName("secondary_uses")] IReadOnlyList<string>? SecondaryUses = null,
    [property: JsonPropertyName("source_column")] int? SourceColumn = null);

public sealed record ChannelIdentityUpdate(
    [property: JsonPropertyName("source_sha256")] string SourceSha256,
    [property: JsonPropertyName("channels")] IReadOnlyList<ChannelIdentitySelection> Channels);

public sealed record PreprocessingAnalysisChannels(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("channels")] IReadOnlyList<string> Channels);
