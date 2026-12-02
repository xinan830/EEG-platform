"""Three independent theta/beta EMA series with shared locked bands."""

from app.algorithms.individualized.manifest import metric_manifest
from app.algorithms.individualized.runner import IndividualizedAlgorithm


class FatigueIndexAlgorithm(IndividualizedAlgorithm):
    manifest = metric_manifest("fatigue_index")
