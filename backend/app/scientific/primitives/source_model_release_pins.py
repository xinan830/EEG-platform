"""Independent release-approval pins for the standard-template source model.

This file is intentionally separate from source_model_approval.py so pinning an
independently reviewed validation-report SHA-256 never mutates the scientific
code hashes recorded inside the validation report itself.
"""

from __future__ import annotations

# The upstream data license names a grant for MGH-owned rights and explicitly
# leaves third-party permissions to the distributor. Keep this false until the
# exact MNE-fsaverage-derived files have documented redistribution clearance.
APPROVED_SOURCE_MODEL_LICENSE_REVIEWED = False

# Pinned to the verified 3-seed x 30-location + BEM skull-conductivity validation report.
APPROVED_VALIDATION_REPORT_SHA256 = "ed0386056877e436e3e67c7ccf4fec99cfb1cb840cb577695574c43a8a2a238c"
