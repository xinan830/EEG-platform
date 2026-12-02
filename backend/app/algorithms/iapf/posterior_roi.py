"""Compatibility exports for the shared scientific electrode-role implementation."""

from app.scientific.electrodes.roles import (
    PosteriorRoiPlan,
    canonical_electrode_role,
    resolve_posterior_roi,
    slice_block_channels,
    synthesize_posterior_roi_signals,
)

__all__ = [
    "PosteriorRoiPlan",
    "canonical_electrode_role",
    "resolve_posterior_roi",
    "slice_block_channels",
    "synthesize_posterior_roi_signals",
]
