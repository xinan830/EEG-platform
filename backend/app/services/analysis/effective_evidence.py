"""Compatibility exports for the shared evidence contract."""
from app.core.effective_evidence import (
    EFFECTIVE_EVIDENCE_SCHEMA_VERSION,
    build_effective_evidence_v1,
    compute_canonical_input_digest,
)

__all__ = ["EFFECTIVE_EVIDENCE_SCHEMA_VERSION", "build_effective_evidence_v1", "compute_canonical_input_digest"]
