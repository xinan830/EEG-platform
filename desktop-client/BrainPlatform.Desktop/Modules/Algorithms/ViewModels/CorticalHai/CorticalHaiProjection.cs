using System.Text.Json;

namespace BrainPlatform.Desktop.Modules.Algorithms.ViewModels.CorticalHai;

public sealed record CorticalHaiPoint(double StartSeconds, double EndSeconds,
    IReadOnlyList<double?> Exponents, IReadOnlyList<double?> Offsets, IReadOnlyList<double?> Hai,
    IReadOnlyList<double?> FitQuality, string Quality, string RoiText,
    IReadOnlyList<double?>? CleanRatios = null, IReadOnlyList<double?>? FitErrors = null);

/// <summary>Strict rendering projection of backend arrays; contains no signal processing.</summary>
public static class CorticalHaiProjection
{
    public static CorticalHaiPoint Read(IReadOnlyDictionary<string, JsonElement> arrays,
        double start, double end, string quality, IEnumerable<string> channels)
    {
        if (!double.IsFinite(start) || !double.IsFinite(end) || start < 0 || end <= start)
            throw new InvalidOperationException("CORTICAL_HAI_RESULT_INVALID: 窗口范围无效。");
        double?[] Vector(string field, int count)
        {
            if (!arrays.TryGetValue(field, out var values) || values.ValueKind != JsonValueKind.Array || values.GetArrayLength() != count)
                throw new InvalidOperationException($"CORTICAL_HAI_RESULT_INVALID: {field} 数值维度无效。");
            return values.EnumerateArray().Select(value => value.ValueKind == JsonValueKind.Null ? (double?)null
                : value.TryGetDouble(out var number) && double.IsFinite(number) ? number
                : throw new InvalidOperationException("CORTICAL_HAI_RESULT_INVALID: 科学值必须有限或为空。")).ToArray();
        }
        return new(start, end, Vector("aperiodic_exponent", 4), Vector("aperiodic_offset", 4), Vector("hai", 3),
            Vector("fit_r_squared", 4), quality, RoiText(channels), Vector("clean_ratio", 4), Vector("fit_error", 4));
    }

    internal static string RoiText(IEnumerable<string> channels)
    {
        var sources = channels.ToArray();
        return sources.Length == 4
            ? $"{sources[0]} + {sources[1]} + 虚拟 Oz = ({sources[2]} + {sources[3]}) / 2"
            : string.Join(" + ", sources);
    }

    internal static IReadOnlyList<string> ReadSources(JsonElement? provenance)
    {
        if (provenance is not { ValueKind: JsonValueKind.Object } value ||
            !value.TryGetProperty("scientific_pipeline", out var pipeline) ||
            !pipeline.TryGetProperty("electrode_roles", out var roles) ||
            !roles.TryGetProperty("source_channels", out var sources) || sources.ValueKind != JsonValueKind.Array)
            throw new InvalidOperationException("CORTICAL_HAI_RESULT_INVALID: 缺少后端角色来源证据。");
        return sources.EnumerateArray().Select(source => source.GetString()
            ?? throw new InvalidOperationException("CORTICAL_HAI_RESULT_INVALID: 来源通道无效。")).ToArray();
    }

    public static IReadOnlyList<CorticalHaiPoint> ReadFull(StructuredPreviewResponse response)
    {
        if (response.ScientificVersion != "official-cortical-hai-v1")
            throw new InvalidOperationException("CORTICAL_HAI_RESULT_INVALID: 科学版本不匹配。");
        var result = new List<CorticalHaiPoint>();
        if (response.Windows.Count == 0)
        {
            var range = response.ActualRange ?? response.RequestedRange
                ?? throw new InvalidOperationException("CORTICAL_HAI_RESULT_INVALID: 缺少静态范围。");
            result.Add(Read(response.Arrays, range.StartSeconds, range.EndSeconds, "静态结果", response.ChannelOrder));
            return result;
        }
        for (var index = 0; index < response.Windows.Count; index++)
        {
            var window = response.Windows[index];
            if (response.Arrays.Any(item => item.Value.ValueKind != JsonValueKind.Array ||
                item.Value.GetArrayLength() != response.Windows.Count))
                throw new InvalidOperationException("CORTICAL_HAI_RESULT_INVALID: 数值行数与窗口不一致。");
            var arrays = response.Arrays.ToDictionary(item => item.Key, item => item.Value[index]);
            result.Add(Read(arrays, window.GetProperty("start_s").GetDouble(), window.GetProperty("end_s").GetDouble(),
                window.GetProperty("quality").GetString() ?? "unavailable", response.ChannelOrder));
            if (result.Count > 1 && result[^1].EndSeconds <= result[^2].EndSeconds)
                throw new InvalidOperationException("CORTICAL_HAI_RESULT_INVALID: 窗口时间未严格递增。");
        }
        return result;
    }
}
