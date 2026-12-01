using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record IapfFitResponse(
    [property: JsonPropertyName("schema_id")] string Schema,
    [property: JsonPropertyName("run_id")] string RunId,
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("scientific_version")] string ScientificVersion,
    [property: JsonPropertyName("implementation_identity")] string ImplementationIdentity,
    [property: JsonPropertyName("status")] string Status,
    [property: JsonPropertyName("window_index")] int? WindowIndex,
    [property: JsonPropertyName("metadata")] IapfFitMetadata? Metadata,
    [property: JsonPropertyName("axes")] IReadOnlyDictionary<string, double[]> Axes,
    [property: JsonPropertyName("axis_units")] IReadOnlyDictionary<string, string> AxisUnits,
    [property: JsonPropertyName("arrays")] IReadOnlyDictionary<string, double[]> Arrays,
    [property: JsonPropertyName("array_units")] IReadOnlyDictionary<string, string> ArrayUnits,
    [property: JsonPropertyName("reason")] string? Reason);

public sealed record IapfGaussianPeak(
    [property: JsonPropertyName("center_hz")] double CenterHz,
    [property: JsonPropertyName("height_log10")] double HeightLog10,
    [property: JsonPropertyName("sigma_hz")] double SigmaHz);

public sealed record IapfFitMetadata(
    [property: JsonPropertyName("channel")] string Channel,
    [property: JsonPropertyName("actual_range")] TimeRange? ActualRange,
    [property: JsonPropertyName("fit_status")] string FitStatus,
    [property: JsonPropertyName("fit_reason")] string? FitReason,
    [property: JsonPropertyName("model_identity")] string ModelIdentity,
    [property: JsonPropertyName("specparam_version")] string? SpecparamVersion,
    [property: JsonPropertyName("model_r2")] double? ModelR2,
    [property: JsonPropertyName("model_mae_log10")] double? ModelMaeLog10,
    [property: JsonPropertyName("aperiodic_offset_log10")] double? AperiodicOffsetLog10,
    [property: JsonPropertyName("aperiodic_exponent")] double? AperiodicExponent,
    [property: JsonPropertyName("adopted_value_hz")] double? AdoptedValueHz,
    [property: JsonPropertyName("adopted_source")] string? AdoptedSource,
    [property: JsonPropertyName("peak_hz")] double? PeakHz,
    [property: JsonPropertyName("peak_height_log10")] double? PeakHeightLog10,
    [property: JsonPropertyName("peak_sigma_hz")] double? PeakSigmaHz,
    [property: JsonPropertyName("cog_hz")] double? CogHz,
    [property: JsonPropertyName("alpha_residual_ratio")] double? AlphaResidualRatio,
    [property: JsonPropertyName("peak_quality")] string PeakQuality,
    [property: JsonPropertyName("candidate_peaks")] IReadOnlyList<IapfGaussianPeak> CandidatePeaks,
    [property: JsonPropertyName("cog_minus_peak_hz")] double? CogMinusPeakHz = null,
    [property: JsonPropertyName("roi_mode")] string? RoiMode = null,
    [property: JsonPropertyName("roi_channels")] IReadOnlyList<string>? RoiChannels = null,
    [property: JsonPropertyName("source_channels")] IReadOnlyList<string>? SourceChannels = null,
    [property: JsonPropertyName("virtual_oz_sources")] IReadOnlyList<string>? VirtualOzSources = null,
    [property: JsonPropertyName("roi_label")] string? RoiLabel = null);
