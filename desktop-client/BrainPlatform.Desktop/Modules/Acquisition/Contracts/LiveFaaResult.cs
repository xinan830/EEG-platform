using System.Text.Json;
using BrainPlatform.Desktop.Modules.Acquisition.Analysis;

namespace BrainPlatform.Desktop.Modules.Acquisition.Contracts;

/// <summary>Validates the current FAA wire identity before projecting its backend scalar.</summary>
public sealed record LiveFaaResult
{
    public required string Type { get; init; }
    public required string SchemaVersion { get; init; }
    public required string AlgorithmId { get; init; }
    public required string ScientificIdentity { get; init; }
    public required string ImplementationIdentity { get; init; }
    public required string AcquisitionSessionId { get; init; }
    public required long MontageRevision { get; init; }
    public required long Generation { get; init; }
    public required string State { get; init; }
    public required string[] Channels { get; init; }
    public required long StartSample { get; init; }
    public required long EndSample { get; init; }
    public required double StartS { get; init; }
    public required double EndS { get; init; }
    public required double TimeS { get; init; }
    public required double? Value { get; init; }
    public required string Unit { get; init; }
    public required string Quality { get; init; }
    public Dictionary<string, string>? Failure { get; init; }
    public required JsonElement Evidence { get; init; }
    public required JsonElement Provenance { get; init; }

    public static LiveScalarUpdate Read(LiveAnalysisUpdate update)
    {
        if (update.State == "warming_up" || update.Payload.ValueKind != JsonValueKind.Object)
            return new("faa", update.State, update.EndSeconds, null, "dimensionless", "unavailable",
                update.StartSeconds, update.EndSeconds, update.ScientificIdentity, update.FailureCode,
                update.Message, null, null, null, update.SessionId, update.Revision);
        var result = update.Payload.Deserialize<LiveFaaResult>(FaaPeriodResult.JsonOptions)
            ?? throw new JsonException("FAA 结果为空。");
        if (result.Type != "live_faa_result" || result.SchemaVersion != "live-faa-result-v1" ||
            result.AlgorithmId != "faa" || update.AlgorithmId != "faa" ||
            result.ScientificIdentity != "official-faa-v3" || result.ScientificIdentity != update.ScientificIdentity ||
            result.ImplementationIdentity != "faa-live-window-v1-shared-roles" ||
            !Guid.TryParse(result.AcquisitionSessionId, out var session) || session != update.SessionId ||
            result.Generation < 0 || update.Generation is null || result.Generation != update.Generation ||
            result.MontageRevision < 0 || result.MontageRevision != update.MontageRevision ||
            result.State != update.State || result.State is not ("ready" or "unavailable") ||
            result.Unit != "dimensionless" || result.Quality is not ("clean" or "gate_failed") ||
            result.Channels is not { Length: 2 } || result.Channels.Any(string.IsNullOrWhiteSpace) ||
            result.Channels.Distinct(StringComparer.OrdinalIgnoreCase).Count() != 2 ||
            result.StartSample != update.StartSample || result.EndSample != update.EndSample ||
            result.StartSample < 0 || result.EndSample <= result.StartSample || update.SamplingRateHz <= 0 ||
            !double.IsFinite(result.StartS) || !double.IsFinite(result.EndS) || result.StartS < 0 || result.EndS <= result.StartS ||
            result.StartS != update.StartSeconds || result.EndS != update.EndSeconds || result.TimeS != result.EndS ||
            Math.Abs(result.EndS - result.StartS - (result.EndSample - result.StartSample) / (double)update.SamplingRateHz) > 1e-6 ||
            (result.Value is { } number && !double.IsFinite(number)) ||
            (result.State == "ready" && (result.Value is null || result.Quality != "clean")) ||
            (result.State != "ready" && result.Value is not null))
            throw new InvalidOperationException("LIVE_FAA_RESULT_INVALID: FAA 结果身份、时间或单位不匹配。");
        var summary = $"{string.Join(" / ", result.Channels)} · 8–13 Hz · 开头丢弃 0 s";
        return new("faa", result.State, result.TimeS, result.Value, result.Unit, result.Quality,
            result.StartS, result.EndS, result.ScientificIdentity,
            result.Failure?.GetValueOrDefault("code"), result.Failure?.GetValueOrDefault("message"),
            null, null, summary + " · 实时窗内零相位，与回溯连续预处理不等价", update.SessionId, update.Revision,
            RoiLabel: string.Join(" / ", result.Channels));
    }
}
