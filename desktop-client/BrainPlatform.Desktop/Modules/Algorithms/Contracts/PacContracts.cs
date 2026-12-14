using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record PacAnalyzeRequest(
    [property: JsonPropertyName("start_s")] double StartSeconds = 0.0,
    [property: JsonPropertyName("window_s")] double WindowSeconds = 60.0,
    [property: JsonPropertyName("channels")] IReadOnlyList<string>? Channels = null,
    [property: JsonPropertyName("n_surrogates")] int SurrogateCount = 200,
    [property: JsonPropertyName("random_seed")] int RandomSeed = 42,
    [property: JsonPropertyName("fdr_alpha")] double FdrAlpha = 0.05,
    [property: JsonPropertyName("montage_id")] string? MontageId = null,
    [property: JsonPropertyName("preprocessing")] OfflinePreprocessingConfigPayload? Preprocessing = null,
    [property: JsonPropertyName("low_hz")] double LowHz = 1.0,
    [property: JsonPropertyName("high_hz")] double HighHz = 50.0,
    [property: JsonPropertyName("notch_hz")] double? NotchHz = 50.0,
    [property: JsonPropertyName("channel_scope")] string ChannelScope = "selected");

public sealed record PacChannelResultDto(
    [property: JsonPropertyName("channel")] string Channel,
    [property: JsonPropertyName("mi_matrix")] IReadOnlyList<IReadOnlyList<double?>> MiMatrix,
    [property: JsonPropertyName("p_value_matrix")] IReadOnlyList<IReadOnlyList<double?>> PValueMatrix,
    [property: JsonPropertyName("q_value_matrix")] IReadOnlyList<IReadOnlyList<double?>> QValueMatrix,
    [property: JsonPropertyName("significant_matrix")] IReadOnlyList<IReadOnlyList<bool>> SignificantMatrix,
    [property: JsonPropertyName("unavailable_reason_matrix")] IReadOnlyList<IReadOnlyList<string?>> UnavailableReasonMatrix,
    [property: JsonPropertyName("peak_phase_freq_hz")] double? PeakPhaseFreqHz,
    [property: JsonPropertyName("peak_amp_freq_hz")] double? PeakAmpFreqHz,
    [property: JsonPropertyName("peak_mi")] double? PeakMi,
    [property: JsonPropertyName("peak_p_value")] double? PeakPValue,
    [property: JsonPropertyName("peak_q_value")] double? PeakQValue,
    [property: JsonPropertyName("peak_significant")] bool PeakSignificant,
    [property: JsonPropertyName("peak_phase_histogram")] IReadOnlyList<double>? PeakPhaseHistogram,
    [property: JsonPropertyName("valid_cell_count")] int ValidCellCount,
    [property: JsonPropertyName("total_cell_count")] int TotalCellCount,
    [property: JsonPropertyName("inference_status_matrix")] IReadOnlyList<IReadOnlyList<string>> InferenceStatusMatrix,
    [property: JsonPropertyName("tested_cell_count")] int TestedCellCount);

public sealed record PacAnalyzeResponse(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("algorithm_version")] string AlgorithmVersion,
    [property: JsonPropertyName("implementation_version")] string ImplementationVersion,
    [property: JsonPropertyName("start_s")] double StartSeconds,
    [property: JsonPropertyName("end_s")] double EndSeconds,
    [property: JsonPropertyName("sampling_rate_hz")] double SamplingRateHz,
    [property: JsonPropertyName("phase_freqs_hz")] IReadOnlyList<double> PhaseFreqsHz,
    [property: JsonPropertyName("amp_freqs_hz")] IReadOnlyList<double> AmpFreqsHz,
    [property: JsonPropertyName("n_bins")] int BinCount,
    [property: JsonPropertyName("n_surrogates")] int SurrogateCount,
    [property: JsonPropertyName("random_seed")] int RandomSeed,
    [property: JsonPropertyName("fdr_alpha")] double FdrAlpha,
    [property: JsonPropertyName("family_size")] int FamilySize,
    [property: JsonPropertyName("channel_names")] IReadOnlyList<string> ChannelNames,
    [property: JsonPropertyName("available_cortical_channels")] IReadOnlyList<string> AvailableCorticalChannels,
    [property: JsonPropertyName("excluded_non_cortical_channels")] IReadOnlyList<string> ExcludedNonCorticalChannels,
    [property: JsonPropertyName("channels")] IReadOnlyList<PacChannelResultDto> Channels,
    [property: JsonPropertyName("warnings")] IReadOnlyList<string> Warnings,
    [property: JsonPropertyName("provenance")] IReadOnlyDictionary<string, object?>? Provenance = null);
