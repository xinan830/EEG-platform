using System.Text.Json;
using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

/// <summary>Backend-aggregated PSD spectrum across valid windows of a completed full Run.</summary>
public sealed record PsdRunSummaryResponse(
    [property: JsonPropertyName("run_id")] string RunId,
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("status")] string Status,
    [property: JsonPropertyName("quality")] string Quality,
    [property: JsonPropertyName("aggregation")] string Aggregation,
    [property: JsonPropertyName("total_windows")] int TotalWindows,
    [property: JsonPropertyName("valid_windows")] int ValidWindows,
    [property: JsonPropertyName("valid_windows_by_channel")] IReadOnlyDictionary<string, int> ValidWindowsByChannel,
    [property: JsonPropertyName("channel_order")] IReadOnlyList<string> ChannelOrder,
    [property: JsonPropertyName("requested_range")] TimeRange? RequestedRange,
    [property: JsonPropertyName("actual_range")] TimeRange? ActualRange,
    [property: JsonPropertyName("axes")] IReadOnlyDictionary<string, JsonElement> Axes,
    [property: JsonPropertyName("axis_units")] IReadOnlyDictionary<string, string> AxisUnits,
    [property: JsonPropertyName("arrays")] IReadOnlyDictionary<string, JsonElement> Arrays,
    [property: JsonPropertyName("array_units")] IReadOnlyDictionary<string, string> ArrayUnits,
    [property: JsonPropertyName("evidence")] JsonElement? Evidence,
    [property: JsonPropertyName("scientific_version")] string? ScientificVersion,
    [property: JsonPropertyName("implementation_version")] string? ImplementationVersion);
