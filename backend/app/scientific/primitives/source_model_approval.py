"""Release-pinned approval identity for the standard-template source model.

The manifest is descriptive metadata, not an authorization authority. A release
must match these reviewed hashes and the reviewed validation-report digest.
Changing a model asset requires a new review and a deliberate pin update here.
"""

from __future__ import annotations

APPROVED_SOURCE_MODEL_ID = "fsaverage-ico5-bem3-sloreta-v1"
APPROVED_SOURCE_MODEL_VERSION = "v1"
APPROVED_SOURCE_ALGORITHM_VERSION = "source-localization-v2-full-window-summary"
APPROVED_MNE_VERSION = "1.13.2"
APPROVED_VALIDATION_PROFILE = "source-localization-validation-v4"

# Re-export release pins for backward compatibility while keeping them out of
# validation_code_sha256 in the scientific validation report.
from .source_model_release_pins import (  # noqa: E402,F401
    APPROVED_SOURCE_MODEL_LICENSE_REVIEWED,
    APPROVED_VALIDATION_REPORT_SHA256,
)

# The report cannot choose its own acceptance checklist. These are pinned by
# code so omitting a difficult check from a generated report cannot authorize it.
APPROVED_REQUIRED_VALIDATION_CHECKS: tuple[str, ...] = (
    "projection_consistency",
    "permutation_invariance",
    "ref_avg_equivalence",
    "nominal_snr5_dle_median",
    "nominal_snr5_dle_p90",
    "nominal_snr5_hemi_acc",
    "nominal_snr5_failures",
    "jitter_5mm_dle_median",
    "jitter_5mm_hemi_acc",
    "low_snr3_dle_median",
    "sphere_hemi_acc",
    "sphere_dle_median",
    "sphere_sd_median",
    "sphere_failures",
    "bem_skull_conductivity_dle_median",
    "bem_skull_conductivity_hemi_acc",
)
APPROVED_MIN_VALIDATION_SEEDS = 3
APPROVED_MIN_VALIDATION_CASES = 30

APPROVED_ASSET_SHA256: dict[str, str] = {
    "fsaverage-bem-sol.fif": "ad6a6edd2a3793e7a0d916bafe149690ec9f95e0a591dbeaf86ff5ab2150360f",
    "fsaverage-src.fif": "7e772329b88a5741c824e46dc37678717bba8812a7d9ed09ca66380408ded125",
    "fsaverage-trans.fif": "a30002293d88c1a38b5a6998b5287b6dfe60196c6ca7c9e4081faabd77e5010b",
    "LICENSE_NOTICE.txt": "34dc236aabd01e1e98031ec0f907c43507c361f990e7dcc3e438f9aa4968bb3b",
}
APPROVED_DISPLAY_SURFACE_SHA256 = "7b5440bcc850a97af630fd21abff091b5fb550a0d315a68c6836199964453828"
