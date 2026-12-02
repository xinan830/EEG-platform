"""One card owns the composite and three component scores."""

from app.algorithms.individualized.manifest import metric_manifest
from app.algorithms.individualized.runner import IndividualizedAlgorithm


class MeditationFeedbackAlgorithm(IndividualizedAlgorithm):
    manifest = metric_manifest("meditation_feedback")
