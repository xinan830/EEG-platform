"""Run focused scientific and provenance regressions, never clinical validation."""
from pathlib import Path
import subprocess
import sys

# Each entry targets a real assertion. A renamed test must fail collection.
CHECKS = (
    "official_algorithm_numeric_reference_audit",
    "official_algorithm_independent_references",
    "individualized_stateful::test_primary_outputs_against_tone_powers",
    "connectivity::test_wpli_suppresses_zero_lag_volume_conduction_while_coherence_and_plv_detect_it",
    "dynamic_connectivity_states::test_clustering_known_states_zscore_gap_safe_transitions_and_stability",
    "microstates::test_synthetic_data_driven_alignment_gev_and_transitions",
    "gaussian_hmm::test_gaussian_hmm_markov_recovery_lengths_isolation_permutation_and_convergence_gate",
    "envelope_cap_correctness::test_both_fit_modes_report_reconstructable_descriptive_z_patterns",
    "entropy_complexity_map::test_entropy_matches_antropy_and_shannon_reference_and_handles_edge_cases",
    "pac_tort_mi::test_tort_mi_reference_coupled_vs_uncoupled_and_bh_fdr",
    "specparam_panel::test_fixed_exponent_recovery_four_tier_quality_and_ci",
    "source_localization_core::test_prepared_inverse_matches_mne_and_separates_regularization",
    "sleep_staging::test_invalid_probability_stage_sets_are_rejected",
    "spikenet2_backend::test_http_api_lifecycle_review_versioning_export_and_cache",
    "research_evidence_readiness",
    "eeg_comparisons",
    "batch_runs::test_research_quality_and_multi_window_stats_boundaries",
    "batch_runs::test_batch_reports_gate_failed_and_failed_child_outcomes",
)


def run() -> int:
    targets = []
    for check in CHECKS:
        module, separator, case = check.partition("::")
        targets.append(f"tests/test_{module}.py{separator}{case}")
    return subprocess.call(
        [sys.executable, "-m", "pytest", "-q", "-rs", "--tb=short", *targets],
        cwd=Path(__file__).resolve().parents[1],
    )


if __name__ == "__main__":
    raise SystemExit(run())
