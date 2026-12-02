"""Current individualized raw/flat execution; classic BrainBeat stays independent."""

from app.algorithms.individualized.manifest import metric_manifest
from app.algorithms.individualized.runner import IndividualizedAlgorithm


class IndividualizedBrainbeatAlgorithm(IndividualizedAlgorithm):
    manifest = metric_manifest("brainbeat_individualized")
