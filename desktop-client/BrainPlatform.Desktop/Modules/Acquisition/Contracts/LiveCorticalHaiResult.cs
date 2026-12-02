using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.CorticalHai;

namespace BrainPlatform.Desktop.Modules.Acquisition.Contracts;

/// <summary>Versioned wire contract; rejects stale identities, dimensions and units before rendering.</summary>
public sealed record LiveCorticalHaiResult
{
    private static readonly JsonSerializerOptions Options = new() { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower };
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
    public required string Quality { get; init; }
    public required Dictionary<string, double?[]> Values { get; init; }
    public required Dictionary<string, string> Units { get; init; }

    public static CorticalHaiPoint Read(LiveAnalysisUpdate update)
    {
        var result = update.Payload.Deserialize<LiveCorticalHaiResult>(Options)
            ?? throw new JsonException("缺少皮质/快慢波结果。");
        if (result.Type != "live_cortical_hai_result" || result.SchemaVersion != "live-cortical-hai-result-v1" ||
            result.AlgorithmId != "cortical_hai" || result.AlgorithmId != update.AlgorithmId ||
            result.ScientificIdentity != "official-cortical-hai-v1" || result.ScientificIdentity != update.ScientificIdentity ||
            result.ImplementationIdentity != "cortical-hai-live-window-v1" ||
            !Guid.TryParse(result.AcquisitionSessionId, out var sessionId) || sessionId != update.SessionId ||
            result.Generation < 0 || update.Generation is null || result.Generation != update.Generation ||
            result.MontageRevision < 0 || result.MontageRevision != update.MontageRevision ||
            result.State != update.State || result.State is not ("ready" or "partial" or "unavailable") ||
            result.Quality is not ("clean" or "partial" or "gate_failed") ||
            result.StartSample != update.StartSample || result.EndSample != update.EndSample ||
            result.StartSample < 0 || result.EndSample <= result.StartSample || update.SamplingRateHz <= 0 ||
            !double.IsFinite(result.StartS) || !double.IsFinite(result.EndS) || result.StartS < 0 || result.EndS <= result.StartS ||
            result.StartS != update.StartSeconds || result.EndS != update.EndSeconds || result.TimeS != result.EndS ||
            Math.Abs(result.EndS - result.StartS - (result.EndSample - result.StartSample) / (double)update.SamplingRateHz) > 1e-6 ||
            result.Channels is not { Length: 3 or 4 } || result.Channels.Any(string.IsNullOrWhiteSpace) ||
            result.Channels.Distinct(StringComparer.OrdinalIgnoreCase).Count() != result.Channels.Length ||
            result.Values is null || result.Units is null)
            throw new InvalidOperationException("LIVE_CORTICAL_HAI_RESULT_INVALID: 结果身份或时间范围不匹配。");

        foreach (var (field, unit) in new Dictionary<string, string>
        {
            ["aperiodic_exponent"] = "dimensionless", ["aperiodic_offset"] = "log10(V^2/Hz)",
            ["hai"] = "log10_ratio", ["clean_ratio"] = "ratio", ["fit_r_squared"] = "ratio", ["fit_error"] = "log10(V^2/Hz)",
        })
        {
            if (!result.Units.TryGetValue(field, out var actualUnit) || actualUnit != unit ||
                !result.Values.TryGetValue(field, out var values) || values is null || values.Length != (field == "hai" ? 3 : 4) ||
                values.Any(value => value.HasValue && !double.IsFinite(value.Value)))
                throw new InvalidOperationException("LIVE_CORTICAL_HAI_RESULT_INVALID: 数值维度或单位不匹配。");
        }
        return new(result.StartS, result.EndS, result.Values["aperiodic_exponent"], result.Values["aperiodic_offset"],
            result.Values["hai"], result.Values["fit_r_squared"], result.Quality, CorticalHaiProjection.RoiText(result.Channels),
            result.Values["clean_ratio"], result.Values["fit_error"]);
    }
}
