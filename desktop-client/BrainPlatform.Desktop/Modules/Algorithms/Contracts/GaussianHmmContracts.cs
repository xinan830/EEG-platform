using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

public sealed record GaussianHmmAnalyzeRequest(
    [property: JsonPropertyName("start_s")] double StartSeconds = 0.0,
    [property: JsonPropertyName("end_s")] double? EndSeconds = null,
    [property: JsonPropertyName("band")] string Band = "alpha",
    [property: JsonPropertyName("envelope_bin_ms")] double EnvelopeBinMs = 100.0,
    [property: JsonPropertyName("standardize_mode")] string StandardizeMode = "channel_zscore",
    [property: JsonPropertyName("state_count")] int StateCount = 4,
    [property: JsonPropertyName("covariance_type")] string CovarianceType = "diag",
    [property: JsonPropertyName("n_iter")] int NIter = 500,
    [property: JsonPropertyName("tol")] double Tol = 1e-4,
    [property: JsonPropertyName("min_covar")] double MinCovar = 1e-3,
    [property: JsonPropertyName("random_seed")] int RandomSeed = 42,
    [property: JsonPropertyName("restart_count")] int RestartCount = 5,
    [property: JsonPropertyName("compute_candidate_k")] bool ComputeCandidateK = true,
    [property: JsonPropertyName("montage_id")] string? MontageId = null,
    [property: JsonPropertyName("preprocessing")] OfflinePreprocessingConfigPayload? Preprocessing = null,
    [property: JsonPropertyName("low_hz")] double LowHz = 1.0,
    [property: JsonPropertyName("high_hz")] double HighHz = 50.0,
    [property: JsonPropertyName("notch_hz")] double? NotchHz = 50.0);

public sealed record GaussianHmmBinRowDto(
    [property: JsonPropertyName("grid_index")] int GridIndex,
    [property: JsonPropertyName("start_sample")] int StartSample,
    [property: JsonPropertyName("end_sample")] int EndSample,
    [property: JsonPropertyName("start_s")] double StartSeconds,
    [property: JsonPropertyName("end_s")] double EndSeconds,
    [property: JsonPropertyName("center_s")] double CenterSeconds,
    [property: JsonPropertyName("available")] bool Available,
    [property: JsonPropertyName("unavailable_reason")] string? UnavailableReason,
    [property: JsonPropertyName("state_id")] int? StateId,
    [property: JsonPropertyName("state_label")] string? StateLabel,
    [property: JsonPropertyName("posterior_prob")] double? PosteriorProb);

public sealed record GaussianHmmStateSummaryDto(
    [property: JsonPropertyName("state_id")] int StateId,
    [property: JsonPropertyName("state_label")] string StateLabel,
    [property: JsonPropertyName("bin_count")] int BinCount,
    [property: JsonPropertyName("occupancy")] double Occupancy,
    [property: JsonPropertyName("run_count")] int RunCount,
    [property: JsonPropertyName("occurrence_per_valid_min")] double OccurrencePerValidMin,
    [property: JsonPropertyName("mean_duration_s")] double MeanDurationSeconds,
    [property: JsonPropertyName("mean_envelope_uv")] double MeanEnvelopeUv,
    [property: JsonPropertyName("max_envelope_uv")] double MaxEnvelopeUv,
    [property: JsonPropertyName("emission_mean_uv")] IReadOnlyList<double?> EmissionMeanUv,
    [property: JsonPropertyName("emission_mean_z")] IReadOnlyList<double?> EmissionMeanZ,
    [property: JsonPropertyName("emission_var_uv2")] IReadOnlyList<double?> EmissionVarUv2,
    [property: JsonPropertyName("topomap")] EnvelopeCapTopomapDto Topomap);

public sealed record GaussianHmmTransitionRowDto(
    [property: JsonPropertyName("from_state_id")] int FromStateId,
    [property: JsonPropertyName("from_state_label")] string FromStateLabel,
    [property: JsonPropertyName("outgoing_count")] int? OutgoingCount,
    [property: JsonPropertyName("probabilities")] IReadOnlyList<double>? Probabilities,
    [property: JsonPropertyName("unavailable_reason")] string? UnavailableReason);

public sealed record GaussianHmmCandidateKDto(
    [property: JsonPropertyName("state_count")] int StateCount,
    [property: JsonPropertyName("n_params")] int NParams,
    [property: JsonPropertyName("log_likelihood")] double LogLikelihood,
    [property: JsonPropertyName("aic")] double Aic,
    [property: JsonPropertyName("bic")] double Bic);

public sealed record GaussianHmmConvergenceDto(
    [property: JsonPropertyName("converged")] bool Converged,
    [property: JsonPropertyName("n_iter_used")] int NIterUsed,
    [property: JsonPropertyName("log_likelihood")] double LogLikelihood,
    [property: JsonPropertyName("n_params")] int NParams,
    [property: JsonPropertyName("aic")] double Aic,
    [property: JsonPropertyName("bic")] double Bic,
    [property: JsonPropertyName("converged_restart_count")] int ConvergedRestartCount,
    [property: JsonPropertyName("restart_count")] int RestartCount,
    [property: JsonPropertyName("best_seed")] int BestSeed);

public sealed record GaussianHmmStabilityDto(
    [property: JsonPropertyName("repeat_count")] int RepeatCount,
    [property: JsonPropertyName("converged_count")] int ConvergedCount,
    [property: JsonPropertyName("seeds")] IReadOnlyList<int> Seeds,
    [property: JsonPropertyName("ari_values")] IReadOnlyList<double> AriValues,
    [property: JsonPropertyName("mean_ari")] double? MeanAri,
    [property: JsonPropertyName("min_ari")] double? MinAri);

public sealed record GaussianHmmAnalyzeResponse(
    [property: JsonPropertyName("recording_id")] string RecordingId,
    [property: JsonPropertyName("algorithm_version")] string AlgorithmVersion,
    [property: JsonPropertyName("model_family")] string ModelFamily,
    [property: JsonPropertyName("implementation_version")] string ImplementationVersion,
    [property: JsonPropertyName("hmmlearn_version")] string HmmlearnVersion,
    [property: JsonPropertyName("band")] string Band,
    [property: JsonPropertyName("band_label")] string BandLabel,
    [property: JsonPropertyName("band_range_hz")] IReadOnlyList<double> BandRangeHz,
    [property: JsonPropertyName("envelope_unit")] string EnvelopeUnit,
    [property: JsonPropertyName("sfreq_hz")] double SfreqHz,
    [property: JsonPropertyName("requested_start_s")] double RequestedStartSeconds,
    [property: JsonPropertyName("requested_end_s")] double RequestedEndSeconds,
    [property: JsonPropertyName("actual_start_s")] double ActualStartSeconds,
    [property: JsonPropertyName("actual_end_s")] double ActualEndSeconds,
    [property: JsonPropertyName("envelope_bin_ms")] double EnvelopeBinMs,
    [property: JsonPropertyName("effective_bin_s")] double EffectiveBinSeconds,
    [property: JsonPropertyName("bin_samples")] int BinSamples,
    [property: JsonPropertyName("edge_trim_samples")] int EdgeTrimSamples,
    [property: JsonPropertyName("edge_trim_s")] double EdgeTrimSeconds,
    [property: JsonPropertyName("standardize_mode")] string StandardizeMode,
    [property: JsonPropertyName("covariance_type")] string CovarianceType,
    [property: JsonPropertyName("state_count")] int StateCount,
    [property: JsonPropertyName("excluded_constant_channel_count")] int ExcludedConstantChannelCount,
    [property: JsonPropertyName("random_seed")] int RandomSeed,
    [property: JsonPropertyName("restart_count")] int RestartCount,
    [property: JsonPropertyName("channels")] IReadOnlyList<string> Channels,
    [property: JsonPropertyName("excluded_non_cortical_channels")] IReadOnlyList<string> ExcludedNonCorticalChannels,
    [property: JsonPropertyName("total_bin_count")] int TotalBinCount,
    [property: JsonPropertyName("valid_bin_count")] int ValidBinCount,
    [property: JsonPropertyName("unavailable_bin_count")] int UnavailableBinCount,
    [property: JsonPropertyName("valid_run_count")] int ValidRunCount,
    [property: JsonPropertyName("valid_duration_s")] double ValidDurationSeconds,
    [property: JsonPropertyName("coverage_ratio")] double CoverageRatio,
    [property: JsonPropertyName("topomap_available")] bool TopomapAvailable,
    [property: JsonPropertyName("topomap_unavailable_reason")] string? TopomapUnavailableReason,
    [property: JsonPropertyName("convergence")] GaussianHmmConvergenceDto Convergence,
    [property: JsonPropertyName("states")] IReadOnlyList<GaussianHmmStateSummaryDto> States,
    [property: JsonPropertyName("bins")] IReadOnlyList<GaussianHmmBinRowDto> Bins,
    [property: JsonPropertyName("learned_transition_matrix")] IReadOnlyList<GaussianHmmTransitionRowDto> LearnedTransitionMatrix,
    [property: JsonPropertyName("empirical_transition_matrix")] IReadOnlyList<GaussianHmmTransitionRowDto> EmpiricalTransitionMatrix,
    [property: JsonPropertyName("candidate_k_diagnostics")] IReadOnlyList<GaussianHmmCandidateKDto> CandidateKDiagnostics,
    [property: JsonPropertyName("stability")] GaussianHmmStabilityDto Stability,
    [property: JsonPropertyName("warnings")] IReadOnlyList<string> Warnings,
    [property: JsonPropertyName("provenance")] IReadOnlyDictionary<string, object?>? Provenance = null);
