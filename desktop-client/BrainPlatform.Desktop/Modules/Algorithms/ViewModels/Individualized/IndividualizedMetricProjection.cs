using System.Text.Json;

namespace BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Individualized;

public sealed record IndividualizedMetricPoint(double StartSeconds, double EndSeconds,
    IReadOnlyDictionary<string, double?> Values, IReadOnlyDictionary<string, string> States,
    string Quality, string RoiText, bool IapfLocked, double? IapfHz, long Epoch, string DiagnosticText);

/// <summary>Strict backend value projection; no spectral calculations or smoothing.</summary>
public static class IndividualizedMetricProjection
{
    public static readonly IReadOnlyDictionary<string, string[]> Fields = new Dictionary<string, string[]>
    {
        ["meditation_feedback"] = ["relaxation", "spatial_distribution", "rhythm_stability", "composite_meditation"],
        ["brainbeat_individualized"] = ["brainbeat", "brainbeat_flat"],
        ["fatigue_index"] = ["Fz", "Pz", "Oz"],
    };
    public static string Version(string id) => id switch
    {
        "meditation_feedback" => "official-meditation-feedback-v1",
        "brainbeat_individualized" => "official-brainbeat-individualized-v3-raw-and-flat-ema",
        "fatigue_index" => "official-fatigue-index-v1",
        _ => throw new InvalidOperationException("未知个体化算法。"),
    };
    public static string Title(string id) => id switch
    {
        "meditation_feedback" => "冥想反馈",
        "brainbeat_individualized" => "个体化脑负荷",
        "fatigue_index" => "疲劳度比",
        _ => id,
    };
    public static string Label(string field) => field switch
    {
        "relaxation" => "放松度", "spatial_distribution" => "空间分布",
        "rhythm_stability" => "节律稳定性", "composite_meditation" => "综合冥想分",
        "brainbeat" => "原始谱", "brainbeat_flat" => "去 1/f 残差谱", _ => field,
    };

    public static IndividualizedMetricPoint Read(string id, IReadOnlyDictionary<string, JsonElement> arrays,
        double start, double end, string quality, IEnumerable<string> channels, JsonElement evidence)
    {
        if (!double.IsFinite(start) || !double.IsFinite(end) || start < 0 || end <= start)
            throw new InvalidOperationException("INDIVIDUALIZED_RESULT_INVALID: 窗口范围无效。");
        var fields = Fields[id];
        var values = fields.ToDictionary(field => field, field =>
        {
            if (!arrays.TryGetValue(field, out var vector) || vector.ValueKind != JsonValueKind.Array || vector.GetArrayLength() != 1)
                throw new InvalidOperationException($"INDIVIDUALIZED_RESULT_INVALID: {field} 维度无效。");
            var value = vector[0];
            if (value.ValueKind == JsonValueKind.Null) return (double?)null;
            if (value.ValueKind != JsonValueKind.Number || !value.TryGetDouble(out var number) || !double.IsFinite(number) ||
                number < 0 || id == "meditation_feedback" && number > 100)
                throw new InvalidOperationException("INDIVIDUALIZED_RESULT_INVALID: 科学值必须有限或为空。");
            return number;
        });
        var state = evidence.TryGetProperty("extensions", out var extensions)
            ? extensions.GetProperty("individualized_state") : evidence.GetProperty("individualized_state");
        var locked = state.GetProperty("iapf_locked").GetBoolean();
        var hz = state.GetProperty("iapf_hz");
        double? frequency = hz.ValueKind == JsonValueKind.Null ? null : hz.GetDouble();
        if (locked != frequency.HasValue || frequency.HasValue && (!double.IsFinite(frequency.Value) || frequency < 7 || frequency > 13) ||
            !locked && values.Values.Any(value => value.HasValue))
            throw new InvalidOperationException("INDIVIDUALIZED_RESULT_INVALID: 先验不能作为个体化科学值。");
        var states = state.GetProperty("states").EnumerateObject().ToDictionary(item => item.Name, item => item.Value.GetString() ?? "unavailable");
        if (!fields.ToHashSet().SetEquals(states.Keys))
            throw new InvalidOperationException("INDIVIDUALIZED_RESULT_INVALID: 系列状态不完整。");
        var epoch = state.GetProperty("generation").GetInt64();
        if (epoch < 0) throw new InvalidOperationException("INDIVIDUALIZED_RESULT_INVALID: 状态代次无效。");
        var sourceNames = channels.ToArray();
        var roi = CorticalHai.CorticalHaiProjection.RoiText(sourceNames);
        var diagnostics = state.GetProperty("diagnostics");
        var details = diagnostics.TryGetProperty("component_weights", out var weights)
            ? $"综合权重：{weights.GetRawText()}" : "各曲线独立预热与质量状态";
        return new(start, end, values, states, quality, roi, locked, frequency, epoch, details);
    }

    public static IReadOnlyList<IndividualizedMetricPoint> ReadFull(string id, StructuredPreviewResponse response)
    {
        if (response.ScientificVersion != Version(id))
            throw new InvalidOperationException("INDIVIDUALIZED_RESULT_INVALID: 科学版本不匹配。");
        var points = new List<IndividualizedMetricPoint>();
        for (var index = 0; index < response.Windows.Count; index++)
        {
            var window = response.Windows[index];
            var arrays = Fields[id].ToDictionary(field => field, field =>
            {
                if (!response.Arrays.TryGetValue(field, out var rows) || rows.ValueKind != JsonValueKind.Array || rows.GetArrayLength() != response.Windows.Count)
                    throw new InvalidOperationException("INDIVIDUALIZED_RESULT_INVALID: 系列行数不匹配。");
                return rows[index];
            });
            points.Add(Read(id, arrays, window.GetProperty("start_s").GetDouble(), window.GetProperty("end_s").GetDouble(),
                window.GetProperty("quality").GetString() ?? "unavailable", response.ChannelOrder, window.GetProperty("evidence")));
            if (points.Count > 1 && points[^1].EndSeconds <= points[^2].EndSeconds)
                throw new InvalidOperationException("INDIVIDUALIZED_RESULT_INVALID: 时间未严格递增。");
        }
        if (points.Count == 0)
        {
            var range = response.ActualRange ?? response.RequestedRange ?? throw new InvalidOperationException("缺少结果范围。");
            var evidence = response.Official ?? throw new InvalidOperationException("INDIVIDUALIZED_RESULT_INVALID: 缺少静态状态证据。");
            points.Add(Read(id, response.Arrays, range.StartSeconds, range.EndSeconds, "静态末帧", response.ChannelOrder, evidence));
        }
        return points;
    }
}
