using System.Text.Json;
using BrainPlatform.Desktop.Modules.Acquisition.Analysis;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Individualized;

namespace BrainPlatform.Desktop.Modules.Acquisition.Contracts;

/// <summary>Validate the versioned stateful payload and its enclosing acquisition identity.</summary>
internal static class LiveMetricSeriesResult
{
    internal static IndividualizedMetricPoint Read(LiveAnalysisUpdate update)
    {
        var payload = update.Payload;
        string Text(string key) => payload.GetProperty(key).GetString() ?? "";
        var id = update.AlgorithmId;
        if (!IndividualizedMetricProjection.Fields.ContainsKey(id) || Text("type") != "live_metric_series_result" ||
            Text("schema_version") != "live-metric-series-v1" || Text("algorithm_id") != id ||
            !Guid.TryParse(Text("acquisition_session_id"), out var session) || session != update.SessionId ||
            Text("scientific_identity") != IndividualizedMetricProjection.Version(id) || update.ScientificIdentity != Text("scientific_identity") ||
            Text("implementation_identity") != $"{id.Replace('_', '-')}-live-window-v1" || Text("state") != update.State ||
            payload.GetProperty("montage_revision").GetInt64() != update.MontageRevision ||
            payload.GetProperty("generation").GetInt64() != update.Generation || update.Generation is null or < 0 ||
            payload.GetProperty("start_sample").GetInt64() != update.StartSample || payload.GetProperty("end_sample").GetInt64() != update.EndSample ||
            update.StartSeconds is not { } start || update.EndSeconds is not { } end ||
            payload.GetProperty("start_s").GetDouble() != start || payload.GetProperty("end_s").GetDouble() != end ||
            payload.GetProperty("time_s").GetDouble() != end)
            throw new InvalidOperationException("LIVE_METRIC_RESULT_INVALID: 消息身份、版本或范围不匹配。");
        var expected = IndividualizedMetricProjection.Fields[id];
        var rawValues = payload.GetProperty("values");
        var units = payload.GetProperty("units");
        var states = payload.GetProperty("series_states");
        foreach (var mapping in new[] { rawValues, units, states })
            if (mapping.ValueKind != JsonValueKind.Object || !expected.ToHashSet().SetEquals(mapping.EnumerateObject().Select(item => item.Name)))
                throw new InvalidOperationException("LIVE_METRIC_RESULT_INVALID: 输出系列不完整。");
        var unit = id == "meditation_feedback" ? "score_0_100" : "ratio";
        if (units.EnumerateObject().Any(item => item.Value.GetString() != unit))
            throw new InvalidOperationException("LIVE_METRIC_RESULT_INVALID: 单位不匹配。");
        var channels = payload.GetProperty("channels").EnumerateArray().Select(item => item.GetString() ?? "").ToArray();
        if (channels.Length is not (3 or 4) || channels.Any(string.IsNullOrWhiteSpace) || channels.Distinct(StringComparer.OrdinalIgnoreCase).Count() != channels.Length)
            throw new InvalidOperationException("LIVE_METRIC_RESULT_INVALID: 来源通道无效。");
        var evidence = payload.GetProperty("evidence");
        var epoch = payload.GetProperty("state_epoch").GetInt64();
        if (epoch < 0 || evidence.GetProperty("extensions").GetProperty("individualized_state").GetProperty("generation").GetInt64() != epoch)
            throw new InvalidOperationException("LIVE_METRIC_RESULT_INVALID: 状态段不匹配。");
        var arrays = expected.ToDictionary(field => field, field => JsonSerializer.SerializeToElement(new[] { rawValues.GetProperty(field) }));
        var result = IndividualizedMetricProjection.Read(id, arrays, start, end, Text("quality"), channels, evidence);
        if (states.EnumerateObject().Any(item => item.Value.GetString() != result.States[item.Name]))
            throw new InvalidOperationException("LIVE_METRIC_RESULT_INVALID: 系列状态不匹配。");
        return result;
    }
}
