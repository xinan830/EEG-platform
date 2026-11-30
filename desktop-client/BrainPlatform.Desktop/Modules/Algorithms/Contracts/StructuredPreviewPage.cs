using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record StructuredPreviewPage(
    [property: JsonPropertyName("preview")] StructuredPreviewResponse Preview,
    [property: JsonPropertyName("start_window")] int StartWindow,
    [property: JsonPropertyName("total_windows")] int TotalWindows,
    [property: JsonPropertyName("next_window")] int? NextWindow);
