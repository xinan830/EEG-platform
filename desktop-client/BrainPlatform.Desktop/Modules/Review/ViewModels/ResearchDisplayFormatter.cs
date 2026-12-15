namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

internal static class ResearchDisplayFormatter
{
    internal static string FormatReference(IReadOnlyDictionary<string, object?>? provenance) =>
        FormatReference(provenance?.GetValueOrDefault("effective_reference")?.ToString());

    internal static string FormatReference(string? rawValue)
    {
        var raw = rawValue?.Trim();
        if (string.IsNullOrEmpty(raw)) return "未指定参考";

        var key = raw.ToLowerInvariant();
        return key switch
        {
            "acquisition_montage_snapshot" or "acquisition_snapshot" or "acquisition" => "采集参考",
            "average" or "car" or "common_average" or "avg" or "common_average_reference" => "平均参考",
            "linked_ears" or "linked_mastoids" or "a1a2" or "m1m2" => "双耳/乳突参考",
            "native" or "raw" or "recording_native" => "原始参考",
            "bipolar" => "双极导联",
            _ => raw.Contains('_') ? "自定义参考" : raw,
        };
    }
}
