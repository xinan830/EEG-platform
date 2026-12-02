using System.Text.Json;

namespace BrainPlatform.Desktop.Modules.Acquisition.Contracts;

/// <summary>Backend-owned whole-period report, separate from rolling FAA values.</summary>
public sealed record FaaPeriodResult
{
    internal static readonly JsonSerializerOptions JsonOptions = new() { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower };
    public required string SchemaVersion { get; init; }
    public required string AcquisitionSessionId { get; init; }
    public required string PeriodId { get; init; }
    public required string Label { get; init; }
    public required string State { get; init; }
    public required string ScientificIdentity { get; init; }
    public required string ImplementationIdentity { get; init; }
    public required string SourceScope { get; init; }
    public required long MontageRevision { get; init; }
    public required long Generation { get; init; }
    public required long StartSample { get; init; }
    public required long EndSample { get; init; }
    public required double SamplingRateHz { get; init; }
    public required double DiscardS { get; init; }
    public bool Truncated { get; init; }
    public required string[] Channels { get; init; }
    public double? Value { get; init; }
    public required string Unit { get; init; }
    public int CleanEpochs { get; init; }
    public int TotalEpochs { get; init; }
    public required double CleanRatio { get; init; }
    public required double DurationS { get; init; }
    public required double AnalyzedS { get; init; }
    public double? LeftAlphaUv2 { get; init; }
    public double? RightAlphaUv2 { get; init; }
    public string? FailureCode { get; init; }
    public string? Message { get; init; }
    public JsonElement Provenance { get; init; }

    public void Validate(Guid session, string periodId, long montageRevision)
    {
        if (SchemaVersion != "faa-period-result-v1" ||
            !Guid.TryParse(AcquisitionSessionId, out var returnedSession) || returnedSession != session ||
            Generation <= 0 || PeriodId != periodId || MontageRevision != montageRevision || MontageRevision < 0 ||
            ScientificIdentity != "official-faa-v3" || ImplementationIdentity != "faa-period-v1-shared-roles" ||
            State is not ("collecting" or "running" or "ready" or "unavailable" or "interrupted") ||
            SourceScope is not ("preview" or "recording") || Unit != "dimensionless" ||
            StartSample < 0 || EndSample < StartSample ||
            !double.IsFinite(SamplingRateHz) || SamplingRateHz <= 100 ||
            !double.IsFinite(DiscardS) || DiscardS < 0 || DiscardS >= 1800 ||
            EndSample - StartSample > Math.Round(1800 * SamplingRateHz) ||
            Channels is not { Length: 2 } || Channels.Any(string.IsNullOrWhiteSpace) ||
            string.Equals(Channels[0], Channels[1], StringComparison.OrdinalIgnoreCase) ||
            CleanEpochs < 0 || TotalEpochs < CleanEpochs ||
            !double.IsFinite(CleanRatio) || CleanRatio < 0 || CleanRatio > 1 ||
            !double.IsFinite(DurationS) || Math.Abs(DurationS - (EndSample - StartSample) / SamplingRateHz) > 1e-6 ||
            !double.IsFinite(AnalyzedS) || Math.Abs(AnalyzedS - Math.Max(0, EndSample - StartSample - Math.Round(DiscardS * SamplingRateHz)) / SamplingRateHz) > 1e-6 ||
            (TotalEpochs > 0 && Math.Abs(CleanRatio - CleanEpochs / (double)TotalEpochs) > 1e-9) ||
            new[] { Value, LeftAlphaUv2, RightAlphaUv2 }.Any(v => v.HasValue && !double.IsFinite(v.Value)) ||
            (State == "ready" && (Value is null || CleanEpochs < 10 || LeftAlphaUv2 is not > 0 || RightAlphaUv2 is not > 0)) ||
            (State != "ready" && Value is not null))
            throw new InvalidOperationException("FAA_PERIOD_RESULT_INVALID: 时段结果身份、单位或范围无效。");
    }
}
