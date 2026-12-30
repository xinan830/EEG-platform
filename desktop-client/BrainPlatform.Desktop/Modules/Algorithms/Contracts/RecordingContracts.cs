using System.Text.Json.Serialization;
using BrainPlatform.Desktop.Modules.Montages.Domain;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record WpfRecordingRegistrationRequest(
    [property: JsonPropertyName("source_directory")] string SourceDirectory,
    [property: JsonPropertyName("signal_mode")] string SignalMode = "acquisition_montage",
    [property: JsonPropertyName("analysis_montage_profiles")] IReadOnlyList<MontageProfile>? AnalysisMontageProfiles = null);

public sealed record RegisteredRecording(
    [property: JsonPropertyName("id")] string Id,
    [property: JsonPropertyName("original_name")] string OriginalName,
    [property: JsonPropertyName("extension")] string Extension,
    [property: JsonPropertyName("created_at")] string CreatedAt,
    [property: JsonPropertyName("sfreq")] double? SamplingRateHz,
    [property: JsonPropertyName("duration_s")] double? DurationSeconds,
    [property: JsonPropertyName("channels")] IReadOnlyList<string> Channels,
    [property: JsonPropertyName("source_sha256")] string? SourceSha256,
    [property: JsonPropertyName("montage_catalogue")] IReadOnlyList<HistoricalMontageDescriptor>? MontageCatalogue = null,
    [property: JsonPropertyName("raw_channel_labels")] IReadOnlyList<string>? RawChannelLabels = null,
    [property: JsonPropertyName("channel_types")] IReadOnlyList<string>? ChannelTypes = null,
    [property: JsonPropertyName("channel_units")] IReadOnlyList<string>? ChannelUnits = null,
    [property: JsonPropertyName("analysis_channels")] IReadOnlyList<string>? AnalysisChannels = null,
    [property: JsonPropertyName("selected_montage_id")] string? SelectedMontageId = null,
    [property: JsonPropertyName("import_version")] string? ImportVersion = null);

public sealed record HistoricalMontageFormula(
    [property: JsonPropertyName("positive")] string Positive,
    [property: JsonPropertyName("negative_kind")] string NegativeKind,
    [property: JsonPropertyName("negative_labels")] IReadOnlyList<string> NegativeLabels);

public sealed record HistoricalMontageOutput(
    [property: JsonPropertyName("id")] string Id,
    [property: JsonPropertyName("label")] string Label,
    [property: JsonPropertyName("role")] string Role,
    [property: JsonPropertyName("unit")] string Unit,
    [property: JsonPropertyName("available")] bool Available,
    [property: JsonPropertyName("unavailable_reason")] string? UnavailableReason,
    [property: JsonPropertyName("formula")] HistoricalMontageFormula? Formula = null);

public sealed record HistoricalMontageDescriptor(
    [property: JsonPropertyName("id")] string Id,
    [property: JsonPropertyName("revision")] string Revision,
    [property: JsonPropertyName("fingerprint")] string Fingerprint,
    [property: JsonPropertyName("label")] string Label,
    [property: JsonPropertyName("is_acquisition_default")] bool IsAcquisitionDefault,
    [property: JsonPropertyName("available")] bool Available,
    [property: JsonPropertyName("unavailable_reason")] string? UnavailableReason,
    [property: JsonPropertyName("outputs")] IReadOnlyList<HistoricalMontageOutput> Outputs,
    [property: JsonPropertyName("source_profile_id")] string? SourceProfileId = null,
    [property: JsonPropertyName("snapshot_source")] string? SnapshotSource = null,
    [property: JsonPropertyName("hardware_reference")] string? HardwareReference = null,
    [property: JsonPropertyName("hardware_ground")] string? HardwareGround = null,
    [property: JsonPropertyName("average_reference_labels")] IReadOnlyList<string>? AverageReferenceLabels = null);

/// <summary>Removes duplicate historical projections returned by older backends.</summary>
public static class HistoricalMontageCatalogue
{
    public static IReadOnlyList<HistoricalMontageDescriptor> Deduplicate(
        IEnumerable<HistoricalMontageDescriptor> profiles)
    {
        ArgumentNullException.ThrowIfNull(profiles);
        var identities = new HashSet<string>(StringComparer.Ordinal);
        var projections = new HashSet<string>(StringComparer.Ordinal);
        var result = new List<HistoricalMontageDescriptor>();
        foreach (var profile in profiles)
        {
            if (!identities.Add(profile.Id) ||
                !projections.Add(CreateProjectionIdentity(profile)))
            {
                continue;
            }

            result.Add(profile);
        }

        return result;
    }

    private static string CreateProjectionIdentity(HistoricalMontageDescriptor profile)
    {
        var outputs = string.Join('|', profile.Outputs.Select(output => string.Join(':',
            output.Id.Trim(),
            output.Label.Trim(),
            output.Role.Trim(),
            output.Unit.Trim(),
            output.Available,
            output.UnavailableReason?.Trim() ?? string.Empty,
            output.Formula?.Positive.Trim() ?? string.Empty,
            output.Formula?.NegativeKind.Trim() ?? string.Empty,
            output.Formula?.NegativeLabels is { } negs ? string.Join(',', negs.Select(n => n.Trim())) : string.Empty)));
        var avg = profile.AverageReferenceLabels is { } pool
            ? string.Join(',', pool.Select(n => n.Trim()))
            : string.Empty;
        return string.Join('\u001F',
            profile.Label.Trim(),
            profile.Revision.Trim(),
            profile.SnapshotSource?.Trim() ?? string.Empty,
            avg,
            outputs);
    }
}
