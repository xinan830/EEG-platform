"""Runtime results carrying the optional IAPF fit contract."""

from pydantic import Field

from app.algorithm_runtime.contracts import AlgorithmResult, AlgorithmSeriesResult
from app.scientific.contracts.iapf_fit import IapfFitArtifact, IapfFitMetadata, IapfGaussianPeak

__all__ = ["IapfAlgorithmResult", "IapfAlgorithmSeriesResult", "IapfFitArtifact", "IapfFitMetadata", "IapfGaussianPeak"]


class IapfAlgorithmResult(AlgorithmResult):
    fit_diagnostics: IapfFitArtifact | None = None


class IapfAlgorithmSeriesResult(AlgorithmSeriesResult):
    fit_diagnostics: list[IapfFitArtifact | None] = Field(default_factory=list)
