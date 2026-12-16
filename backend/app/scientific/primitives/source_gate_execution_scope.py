"""Request-local reuse of source-model approval during bounded inverse batches."""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

AssetSignature = tuple[tuple[str, str], ...]
_approved: ContextVar[tuple[Path, AssetSignature, dict[str, object]] | None] = ContextVar(
    "approved_source_model_for_request", default=None,
)


@contextmanager
def reuse_source_gate_for_batches(
    base: Path, status: Mapping[str, object], signature: AssetSignature,
) -> Iterator[None]:
    """Hold the approval obtained by a strict check for this execution context."""
    token = _approved.set((base, signature, dict(status)))
    try:
        yield
    finally:
        _approved.reset(token)


def approved_batch_gate(base: Path) -> tuple[AssetSignature, dict[str, object]] | None:
    """Return the scoped approval only for the same resolved asset directory."""
    approved = _approved.get()
    if approved is not None and approved[0] == base:
        return approved[1], approved[2].copy()
    return None
